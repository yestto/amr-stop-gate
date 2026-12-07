# SPDX-License-Identifier: Apache-2.0
"""Create the portable dashboard for a navigation evidence bundle."""
import json
from html import escape
from urllib.parse import quote

from .navigation import METRICS, ROLES


def label(value):
    if value is None:
        return "Unavailable"
    if isinstance(value, float):
        return f"{value:.3f}"
    return escape(str(value))


def track(rows, x_col, y_col, title, same_scale=False):
    points = [(row[x_col], row[y_col]) for row in rows]
    if not points:
        return ""
    width, height = 288, 148
    min_x, max_x = min(x for x, _ in points), max(x for x, _ in points)
    min_y, max_y = min(y for _, y in points), max(y for _, y in points)
    scale_x = width / max(max_x - min_x, 0.01)
    scale_y = height / max(max_y - min_y, 0.01)
    if same_scale:
        scale_x = scale_y = min(scale_x, scale_y)
    coords = " ".join(f"{16 + (x - min_x) * scale_x:.2f},{158 - (y - min_y) * scale_y:.2f}" for x, y in points)
    return f"""<figure><figcaption>{escape(title)}</figcaption>
<svg viewBox="0 0 320 174" role="img" aria-label="{escape(title)}">
<path d="M16 10 V158 H304" fill="none" stroke="#8c9fa1"/>
<polyline points="{coords}" fill="none" stroke="#146e63" stroke-width="2" vector-effect="non-scaling-stroke"/>
</svg><small>x {min_x:.2f} to {max_x:.2f} · y {min_y:.2f} to {max_y:.2f}</small></figure>"""


def protection_detail(row):
    p = row.get("protection")
    if not p:
        return "<p>Protective evidence · HOLD · " + label(row.get("protection_reason", "missing")) + "</p>"
    samples = p["timeline"]
    end = max((r[0] for r in samples), default=1) or 1
    peak = max([.01, *(abs(r[c]) for r in samples for c in (1, 4))])
    paths = []
    for col, color in ((1, "#b1531d"), (4, "#126c63")):
        coords = " ".join(f"{12+r[0]*574/end:.2f},{80-r[col]*66/peak:.2f}" for r in samples)
        paths.append(f'<polyline fill="none" stroke="{color}" points="{coords}" stroke-width="1.8"/>')
    intervals = "".join(f'<rect x="{12+a[0]*574/end:.2f}" y="4" width="{(b[0]-a[0])*574/end:.2f}" '
                        f'height="146" fill="#f5d292"/>' for a,b in zip(samples,samples[1:]) if a[7])
    stops = "".join(f'<li>{label(e["time_s"])} s · {label(e["initiator"])}</li>' for e in p["stops"])
    return (f'<h4>Simulated protective controller · {label(p["status"])}</h4>'
            f'<p>{p["intervention_count"]} overrides · {label(p["intervention_s"])} s · '
            f'{label(p["interventions_per_min"])} interventions/min'
            + (f' · paired change {label(p["paired_delta_intervention_s"])} s' if "paired_delta_intervention_s" in p else "")
            + f'</p><figure><figcaption>Forward velocity · orange Nav2 request, green final drive command, shaded protective field</figcaption>'
            f'<svg viewBox="0 0 600 156" role="img" aria-label="Requested and applied velocity">{intervals}'
            f'<path d="M12 80 H586" stroke="#999"/>{"".join(paths)}</svg>'
            f'<small>0–{end:.2f} s · vertical scale ±{peak:.2f} m/s</small></figure>'
            + (f'<h4>Commanded stop initiators</h4><ul>{stops}</ul>' if stops else ""))


def telemetry_detail(telemetry):
    if not telemetry:
        return "<p>The capture did not establish a usable mission window.</p>"

    def millis(ns):
        return "—" if ns is None else f"{ns / 1_000_000:.2f}"

    rows = "".join(
        f'<tr><th scope="row">{escape(topic)}{" · required" if row["required"] else ""}</th>'
        f'<td>{label(", ".join(row["timestamp_bases"]) or "Unavailable")}</td>'
        f'<td>{row["samples_in_window"]}</td><td>{row["samples_excluded"]}</td>'
        f'<td>{millis(row["max_observation_gap_ns"])}</td>'
        f'<td>{millis(row["max_source_to_log_delta_ns"])}</td></tr>'
        for topic, row in telemetry["channels"].items()
    )
    reasons = "".join(f'<li>{label(reason)}</li>' for reason in telemetry["reasons"])
    return (f'<details><summary>Telemetry coverage · {label(telemetry["status"])}</summary>'
            '<p>Coverage counts samples whose source and MCAP log timestamps are inside the mission. '
            'Clock offsets use the simulation timeline.</p>'
            f'{f"<ul>{reasons}</ul>" if reasons else ""}'
            '<table><thead><tr><th>ROS 2 topic</th><th>Time basis</th><th>In window</th><th>Excluded</th>'
            '<th>Largest gap (ms)</th><th>Largest source to log delta (ms)</th></tr></thead>'
            f'<tbody>{rows}</tbody></table></details>')


def run_detail(scenario, number, role, row):
    metrics = row["metrics"]
    base = f"captures/{scenario}/{number}/{role}"
    files = "".join(f'<li><a href="{base}/{quote(name)}" download>{escape(name)}</a></li>'
                    for name in row["files_sha256"] if name.startswith("bag"))
    goals = "".join(
        f'<li>Goal {goal["goal"]} · {label(goal["status"])} at {label(goal["time_s"])} s · '
        f'{label(goal["goal_error_m"])} m from target · heading error {label(goal["goal_heading_error_rad"])} rad'
        f' · {label(goal["recoveries"])} recoveries</li>'
        for goal in row.get("goals", ()))
    actions = "".join(f"<li>{label(t)} s · action {label(action)} · {label(zone)}</li>"
                      for t, action, zone in row.get("monitor_events", []))
    reasons = "".join(f"<li>{label(reason)}</li>" for reason in row["reasons"])
    measurement_rows = "".join(f"<tr><th>{label(title)}</th><td>{label(metrics.get(key))}</td></tr>"
                               for key, title in METRICS.items())
    if "sampled_clearance_time_s" in metrics:
        measurement_rows += ("<tr><th>Time of closest sampled approach (s)</th>"
                             f"<td>{label(metrics['sampled_clearance_time_s'])}</td></tr>")
    diagnostics = ""
    if row.get("crossing_diagnostics"):
        data = row["crossing_diagnostics"]
        diagnostics = ('<details><summary>Moving-pallet timing and command chain</summary><pre>'
                       + escape(json.dumps(data, indent=2)) + '</pre></details>')
    series = metrics.get("timeline", [])
    charts = (track(series, 1, 2, "Gazebo trajectory (m)", same_scale=True),
              track(series, 0, 3, "Speed (m/s) over mission time (s)"),
              track(series, 0, 4, "Translation acceleration (m/s²) over mission time (s)"))
    return f"""<details><summary>Trial {number} · {role.capitalize()} · {label(row["status"])}
 · {label(row.get("verdict", row["clearance_decision"]))}</summary>
{f"<ul>{reasons}</ul>" if reasons else ""}
<div class="charts">{"".join(charts)}</div>
<table><tbody>{measurement_rows}</tbody></table>
{f"<h4>Action results</h4><ul>{goals}</ul>" if goals else ""}
{f"<h4>Collision Monitor state events</h4><ul>{actions}</ul>" if actions else ""}
{protection_detail(row)}
{telemetry_detail(row.get("telemetry"))}
{diagnostics}
{f"<h4>MCAP and metadata</h4><ul>{files}</ul>" if files else ""}
</details>"""


def paired_trajectory(pair, boxes):
    rows = {role: pair[role]["metrics"].get("timeline", []) for role in ROLES}
    if not any(rows.values()):
        return ""
    # Warehouse fixtures share fixed world coordinates. Draw both paths at the same scale.
    walls = "".join(f'<rect x="{x - w / 2}" y="{-y - h / 2}" width="{w}" height="{h}" fill="#dbe5e4"/>'
                    for x, y, w, h in boxes)
    paths = []
    for role, color in zip(ROLES, ("#2059aa", "#0c705c")):
        if not rows[role]:
            continue
        coordinates = " ".join(f"{x:.3f},{-y:.3f}" for _, x, y, *_ in rows[role])
        paths.append(f'<polyline points="{coordinates}" stroke="{color}" stroke-width="2" '
                     'fill="none" vector-effect="non-scaling-stroke"/>')
        metrics = pair[role]["metrics"]
        if metrics["moving_obstacle_timeline"]:
            obstacle = " ".join(f"{x:.3f},{-y:.3f}" for _, x, y in metrics["moving_obstacle_timeline"])
            paths.append(f'<polyline points="{obstacle}" stroke="{color}" stroke-width="1.5" stroke-dasharray="4 4" '
                         'fill="none" vector-effect="non-scaling-stroke"/>')
        if pair[role]["clearance_decision"] == "BLOCK":
            x, y = metrics["sampled_clearance_position_m"]
            paths.append(f'<circle cx="{x:.3f}" cy="{-y:.3f}" r=".10" fill="#aa3828"/>')
    legend = " · ".join(f'<span style="color:{color}">{role.capitalize()}</span>'
                        for role, color in zip(ROLES, ("#2059aa", "#0c705c")) if rows[role])
    if any(pair[role]["metrics"].get("moving_obstacle_timeline") for role in ROLES):
        legend += " · dashed lines show pallet motion"
    return (f'<figure class="overlay"><figcaption>Trajectories over the warehouse map · {legend}</figcaption>'
            '<svg viewBox="-3.8 -3.3 7.6 6.6" role="img" aria-label="Paired trajectories and static obstacles">'
            + walls + "".join(paths) + '</svg></figure>')


def navigation_report(result):
    sections = []
    for scenario in result["scenarios"]:
        rows = []
        for name, item in scenario["metrics"].items():
            lo, hi = item["paired_delta_range"]
            rows.append(f"<tr><th>{label(METRICS[name])}</th><td>{label(item['baseline'])}</td>"
                        f"<td>{label(item['candidate'])}</td><td>{label(item['paired_delta_median'])}</td>"
                        f"<td>{label(lo)} to {label(hi)}</td></tr>")
        table = ("<table><thead><tr><th>Metric</th><th>Baseline median</th><th>Candidate median</th>"
                 "<th>Median candidate − baseline</th><th>Observed range</th></tr></thead><tbody>"
                 + "".join(rows) + "</tbody></table>") if rows else ""
        trials = "".join(
            f'<details><summary>Trial {number} · paired trajectories and run evidence</summary>'
            + paired_trajectory(pair, scenario["static_boxes"])
            + "".join(run_detail(scenario["id"], number, role, pair[role]) for role in ROLES)
            + '</details>' for number, pair in enumerate(scenario["trials"], 1))
        counts = " · ".join(f"{role.capitalize()} " + ", ".join(f"{label(state)} {count}" for state, count in
                           scenario["action_outcomes"][role].items()) for role in ROLES)
        success = " · ".join(f"{role.capitalize()} success {rate:.0%}"
                             for role, rate in scenario["success_rate"].items() if rate is not None)
        sections.append(f'<section><h2>{label(scenario["id"])}</h2><p><strong>{label(scenario["outcome"])}</strong>'
                        f' · Expected {label(scenario["expected"])}</p><p>{counts}</p>'
                        f'{f"<p>{success}</p>" if success else ""}{table}{trials}</section>')
    changes = "".join(
        f'<tr><th>{label(" / ".join(row["path"]))}</th><td>{label(json.dumps(row["baseline"], ensure_ascii=False))}</td>'
        f'<td>{label(json.dumps(row["candidate"], ensure_ascii=False))}</td></tr>' for row in result["config_diff"])
    requirements = ""
    plan = result["retest_plan"]
    if plan:
        requirements = "".join(
            f'<li><strong>{label(req["id"])} · {label(req["status"])}</strong> · {label(req["statement"])}'
            + "<ul>" + "".join(f'<li>{label(check["id"])} · {label(check["environment"])} · {label(check["procedure"])}</li>'
                               for check in req["checks"] if req["status"] != "UNCHANGED") + "</ul></li>"
            for req in plan["requirements"])
    stop = result["stop_result"]
    source = (f'<a href="stopping/report.html">{label(stop["requirement_id"])} · {label(stop["decision"])}</a>'
              if stop else "Each trial lists its in-mission stop-source evidence.")
    decision = result["decision"]
    scope = result.get("impact", {})
    mapped = "".join(f'<li>{label(key)} · {label(rule["component"])} · '
                     f'{label(", ".join(rule["scenarios"]))}</li>' for key,rule in scope.get("mapped",{}).items())
    physical = "".join(
        f'<li><details><summary>{label(key)} · {label(rule["status"])} · {label(rule["owner"])}</summary>'
        f'<dl><dt>Requirement</dt><dd>{label(rule["requirement"])}</dd>'
        f'<dt>Procedure</dt><dd>{label(rule["procedure"])}</dd>'
        f'<dt>Prerequisites</dt><dd>{label(rule["prerequisites"])}</dd>'
        f'<dt>Test environment</dt><dd>{label(rule["environment"])}</dd>'
        f'<dt>Required telemetry</dt><dd>{label(", ".join(rule["telemetry"]))}</dd>'
        f'<dt>Acceptance</dt><dd>{label(rule["acceptance"])}</dd>'
        f'<dt>Evidence</dt><dd>{label(rule["evidence"])}</dd></dl></details></li>'
        for key, rule in scope.get("physical_retests", {}).items()
    )
    reasons = "".join(f"<li>{label(reason)}</li>" for reason in result["reasons"])
    return f"""<!doctype html>
<html lang="en"><meta charset="utf-8"><meta name="viewport" content="width=device-width, initial-scale=1">
<title>Nav2 release review · {decision}</title>
<style>
body{{margin:0;background:#f3f6f5;color:#172632;font:16px/1.5 system-ui,sans-serif}}
main{{max-width:72rem;margin:2.5rem auto;padding:0 1.25rem 4rem}}
h1{{font-size:clamp(2rem,6vw,3.2rem);line-height:1.1;margin:.35em 0}}
section{{margin:1.5rem 0;background:#fff;border:1px solid #d4dede;border-radius:10px;padding:1rem 1.2rem;overflow:auto}}
table{{width:100%;border-collapse:collapse;font-variant-numeric:tabular-nums}}
th,td{{text-align:left;vertical-align:top;padding:.5rem .65rem;border-bottom:1px solid #d4dede;overflow-wrap:anywhere}}
a{{color:#146458}} .PASS{{color:#13624f}} .BLOCK{{color:#a22b1c}} .HOLD{{color:#805119}}
summary{{cursor:pointer;padding:.65rem 0}} details{{border-top:1px solid #d4dede}}
.charts{{display:grid;grid-template-columns:repeat(auto-fit,minmax(220px,1fr));gap:1rem}}
figure{{margin:0}} .overlay{{max-width:26rem}} figcaption{{font-size:.92rem;font-weight:600}} svg{{display:block;width:100%}}
</style><main>
<header><h1>Nav2 release review · <span class="{decision}">{decision}</span></h1>
<p>{result["repeats"]} paired trial(s) per scenario · simulation evidence · {label(result["physical_review"])}.</p>
<p><a href="result.json" download>Result and SHA-256 manifest</a> · <a href="captures/suite.json" download>Scenario suite</a>
 · <a href="report.html" download>HTML report</a>
 · <a href="captures/baseline.yaml" download>Baseline YAML</a> · <a href="captures/candidate.yaml" download>Candidate YAML</a></p>
{f"<ul>{reasons}</ul>" if reasons else ""}</header>
<section><h2>Safety verification and physical retests</h2>
<p>Minimum sampled Gazebo clearance · {label(result["limits"]["min_clearance_m"])} m.</p>
<p>{source}</p>
{f"<ul>{requirements}</ul>" if requirements else "<p>Awaiting a requirement catalog.</p>"}
<h3>Physical retests</h3><ul>{physical}</ul>
<p>Physical validation and signed human approval at simulation review creation · pending.
Use the signed release ledger for subsequent site evidence and reviewer decisions.</p></section>
<section><h2>Nav2 parameter changes</h2><ul>{mapped}</ul><table><thead><tr><th>Parameter</th><th>Baseline</th><th>Candidate</th></tr>
</thead><tbody>{changes}</tbody></table></section>
{"".join(sections)}
<footer>Clearance uses sampled simulator motion and a circular fixture footprint. Smoothness uses finite differences
of simulator velocities. Energy consumption requires separate measurement.</footer>
</main></html>
"""
