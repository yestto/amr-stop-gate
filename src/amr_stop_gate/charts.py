# SPDX-License-Identifier: Apache-2.0

import json
import math
from importlib.resources import files

from .evaluate import forward_edge

CHECKPOINTS = (
    ("Lidar reference", "clearance_at_reference_m"),
    ("Recorded stop command", "clearance_at_stop_command_m"),
    ("Closest sampled position", "minimum_sampled_clearance_m"),
)


def timeline_samples(recording, policy, result):
    reference = result["reference_time_s"]
    start, end = result["window_s"]
    target = policy["target_front_x_m"]
    return {
        "clearance": [(p.t - reference, target - forward_edge(p.x, p.yaw, policy))
                      for p in recording.pose if start <= p.t <= end],
        "requested": [(t - reference, speed) for t, speed in recording.requested if start <= t <= end],
        "filtered": [(t - reference, speed) for t, speed in recording.filtered if start <= t <= end],
        "window": [start - reference, end - reference],
        "events": {label: result[key] - reference for label, key in (
            ("command", "stop_command_time_s"), ("closest", "minimum_clearance_time_s"),
            ("rest", "stop_confirmed_time_s"),
        ) if key in result},
    }


def stopping_timeline(result, timelines):
    if not timelines:
        return '<p>Stopping traces are unavailable. See the evidence findings above.</p>'
    omitted = [role.capitalize() for role in result["runs"] if role not in timelines]
    coverage = f'<p>Trace unavailable for {", ".join(omitted)}. See the evidence findings above.</p>' if omitted else ""
    limits = result["limits"]
    keys = ("command", "closest", "rest")
    default_time = 0
    rows, jumps, labels = [], [], []
    for role, timeline in timelines.items():
        name = role.capitalize()
        events = timeline["events"]
        cells = [f'{events[key]:.3f} s' if key in events else '—' for key in keys]
        rows.append(f'<tr><th scope="row">{name}</th>{"".join(f"<td>{cell}</td>" for cell in cells)}</tr>')
        labels.append(f'<span class="trace-role {role}">{name}</span>')
        if "command" in events:
            default_time = events["command"]
            jumps.append(f'<button type="button" data-trace-time="{default_time}">{name} stop</button>')
    payload = {"runs": timelines, "initial": default_time, "clearanceLimit": limits["min_clearance_m"],
               "delayLimit": limits["max_request_delay_s"]}
    data = json.dumps(payload, separators=(",", ":"), allow_nan=False)
    script = files("amr_stop_gate").joinpath("timeline.js").read_text(encoding="utf-8")
    legend = "Dashed commands are requested. Solid commands are filtered."
    if "required_stop_source" in result:
        legend = ("Dashed lines show corroborated software requests. Solid lines show the final applied commands. "
                  "A missing dashed trace indicates unavailable source evidence.")
    return f"""<section class="timeline" aria-labelledby="trace-heading">
<header><h2 id="trace-heading">Stopping timeline</h2>
<p>Time zero is the lidar reference in each recording.</p></header>
{coverage}
<div id="trace-interactive" hidden>
<div class="trace-legend">{"".join(labels)} <span>{legend}</span></div>
<h3>Ground-truth clearance (m)</h3>
<canvas id="trace-clearance" aria-hidden="true"></canvas>
<h3>Forward velocity commands (m/s)</h3>
<canvas id="trace-commands" aria-hidden="true"></canvas>
<p class="trace-thresholds">Dotted lines mark the {limits['min_clearance_m']:.3f} m clearance minimum and {limits['max_request_delay_s']:.3f} s response deadline. Thin colored lines mark the recorded stop commands.</p>
<div class="trace-controls"><label for="trace-clock">Time from lidar reference</label>
<input id="trace-clock" type="range" step="any"><output id="trace-position" for="trace-clock"></output></div>
<div class="trace-jumps"><button type="button" data-trace-time="0">Lidar reference</button>{"".join(jumps)}</div>
<div class="trace-readouts" id="trace-readouts"></div>
</div>
<table class="trace-events"><thead><tr><th scope="col">Run</th><th scope="col">Stop command</th><th scope="col">Closest sample</th><th scope="col">Rest confirmed</th></tr></thead>
<tbody>{"".join(rows)}</tbody></table>
<noscript><p>Enable JavaScript to inspect the recorded traces.</p></noscript>
</section>
<script type="application/json" id="trace-data">{data}</script>
<script>{script}</script>"""


def clearance_chart(result, roles):
    if result["clearance_loss_breakdown_m"] is None:
        return ""
    values = [result["runs"][role][metric] for _, metric in CHECKPOINTS for role in roles]
    limit = result["limits"]["min_clearance_m"]
    minimum, maximum = min(0.0, *values), max(0.0, limit, *values)
    span = maximum - minimum
    if span <= 0.0 or not math.isfinite(span):
        return ""

    def position(value):
        return (value - minimum) / span * 100

    def bar(role, value):
        left = position(min(value, 0.0))
        width = abs(value) / span * 100
        threshold = position(limit)
        zero = position(0.0)
        return f"""<div class="clearance-row">
<span>{role.capitalize()}</span>
<span class="clearance-track" aria-hidden="true">
<span class="clearance-bar {role}" style="left:{left:.6f}%;width:{width:.6f}%"></span>
<span class="clearance-zero" style="left:{zero:.6f}%"></span>
<span class="clearance-limit" style="left:{threshold:.6f}%"></span>
</span>
<span class="clearance-value">{value:.3f} m</span>
</div>"""

    groups = []
    for label, metric in CHECKPOINTS:
        bars = "".join(bar(role, result["runs"][role][metric]) for role in roles)
        groups.append(f'<div class="clearance-group"><h3>{label}</h3>{bars}</div>')
    return f"""<figure class="clearance-chart" aria-labelledby="clearance-heading">
<figcaption>
<h2 id="clearance-heading">Clearance at the recorded checkpoints</h2>
<p>Dashed line · {limit:.3f} m policy minimum. All bars use the same scale.</p>
</figcaption>
{"".join(groups)}
<p class="clearance-scale">Range shown {minimum:.3f} to {maximum:.3f} m</p>
</figure>"""


STYLES = """
.timeline {margin:1.6rem 0; padding:1rem 1.2rem; background:white; border:1px solid #d4dede; border-radius:.4rem}
.timeline h2,.timeline h3,.timeline p {margin:0}
.timeline h3 {font-size:1rem; margin-top:.8rem}
.timeline canvas {display:block; width:100%; height:155px}
.timeline .trace-thresholds,.trace-legend,.trace-readouts,.timeline header p {font-size:.9rem; color:#354e58}
.trace-legend {display:flex; flex-wrap:wrap; gap:.4rem .9rem; align-items:center; margin-top:.6rem}
.trace-role {font-weight:700; white-space:nowrap}
.trace-role::before {content:''; display:inline-block; width:.7em; height:.7em; margin-right:.35em; background:currentColor}
.trace-role.baseline,.trace-role.capture {color:#146858}
.trace-role.candidate {color:#a24520}
.trace-controls,.trace-jumps {display:flex; flex-wrap:wrap; align-items:center; gap:.55rem; margin-top:.65rem}
.trace-controls input {flex:1 1 8rem; accent-color:#146858}
.trace-controls output {min-width:4.75rem; text-align:right; font-variant-numeric:tabular-nums}
.trace-jumps button {cursor:pointer; background:#f3f6f5; color:#172632; border:1px solid #aabbba; border-radius:.25rem; padding:.24rem .5rem; font:inherit; font-size:.9rem}
.trace-readouts {padding:.55rem 0; font-variant-numeric:tabular-nums}
.trace-events {margin-top:.5rem; font-size:.9rem}
@media (max-width:600px) {
  .trace-controls label {flex-basis:100%}
  .trace-events th,.trace-events td {padding:.42em}
}
.clearance-chart {margin:2rem 0; padding:1rem 1.2rem; background:white; border:1px solid #d4dede}
.clearance-chart h2 {margin:0}
.clearance-chart p {margin:.25rem 0 0; color:#354e58}
.clearance-group {margin-top:1rem}
.clearance-group h3 {font-size:1rem; margin:0 0 .25rem}
.clearance-row {display:grid; grid-template-columns:5.1rem minmax(0,1fr) 5.5rem; gap:.55rem; align-items:center}
.clearance-track {background:#eaf0f0; position:relative; height:.9rem; display:block}
.clearance-track span {position:absolute; top:0; height:100%}
.clearance-bar.baseline {background:#146858}
.clearance-bar.candidate {background:#a24520}
.clearance-zero {border-left:1px solid #586970}
.clearance-limit {border-left:2px dashed #162632}
.clearance-value {text-align:right; font-variant-numeric:tabular-nums; white-space:nowrap}
.clearance-chart .clearance-scale {font-size:.85rem; text-align:right; margin-top:.65rem}
@media print {
  .clearance-chart {break-inside:avoid; print-color-adjust:exact; -webkit-print-color-adjust:exact}
}
"""
