# SPDX-License-Identifier: Apache-2.0

import math

CHECKPOINTS = (
    ("Lidar reference", "clearance_at_reference_m"),
    ("Recorded stop command", "clearance_at_stop_command_m"),
    ("Closest sampled position", "minimum_sampled_clearance_m"),
)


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
