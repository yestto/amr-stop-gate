import { Activity, ArrowLeft, ArrowRight, ArrowUpRight, Check, ClipboardCheck, Download, FileCheck2, FileText, GitCompareArrows, ShieldCheck } from 'lucide-react';
import { downloadReview, reviewFiles, type Review, type ReviewResult, type View } from './api';

const centimeters = (value?: number) => value === undefined ? '—' : `${(value * 100).toFixed(1)} cm`;
const seconds = (value?: number) => value === undefined ? '—' : `${value.toFixed(3)} s`;
export const badge = (status: string) => `badge status-${status.toLowerCase()}`;

function metricChange(baseline?: number, candidate?: number) {
  return baseline !== undefined && candidate !== undefined ? candidate - baseline : undefined;
}

function ClearanceChart({ result }: { result: ReviewResult }) {
  const minimum = result.limits.min_clearance_m;
  const rows = Object.entries(result.runs);
  const values = rows.flatMap(([, run]) => run.minimum_sampled_clearance_m === undefined ? [] : [run.minimum_sampled_clearance_m]);
  const low = Math.min(0, ...values);
  const high = Math.max(minimum, ...values, low + 0.01) * 1.08;
  const position = (value: number) => `${(value - low) / (high - low) * 100}%`;

  return <section className="panel clearance-panel" aria-labelledby="clearance-title">
    <header className="panel-title"><div><h2 id="clearance-title">Closest measured clearance</h2><p>Distance between the robot footprint and the obstacle.</p></div><span className="panel-icon"><Activity size={19} /></span></header>
    <div className="clearance-chart">
      {rows.map(([role, run]) => {
        const value = run.minimum_sampled_clearance_m;
        return <div className="clearance-row" key={role}>
          <div className="bar-header"><span>{role === 'baseline' ? 'Baseline' : 'Candidate'}</span><strong>{centimeters(value)}</strong></div>
          <div className="bar-track" aria-hidden="true">
            {value !== undefined && <div className={`bar-fill ${role}`} style={{ left: position(Math.min(0, value)), width: `${Math.abs(value) / (high - low) * 100}%` }} />}
            <div className="bar-limit" style={{ left: position(minimum) }} />
          </div>
        </div>;
      })}
      <div className="chart-legend"><span aria-hidden="true" /> {centimeters(minimum)} policy minimum</div>
    </div>
  </section>;
}

export function Overview({ review, onView }: { review: Review; onView: (view: View) => void }) {
  const { result, retest } = review;
  const { baseline, candidate } = result.runs;
  const delay = metricChange(baseline.reference_to_stop_command_s, candidate.reference_to_stop_command_s);
  const loss = result.clearance_loss_breakdown_m?.total_sampled_clearance_loss;
  const affected = retest?.requirements.filter(requirement => requirement.status === 'RETEST');
  const physical = affected?.flatMap(requirement => requirement.checks.filter(check => check.environment === 'physical'));
  const title: Record<string, string> = { BLOCK: 'This candidate is blocked', PASS: 'This candidate passed the stopping check', HOLD: 'This review needs more evidence' };

  return <>
    <section className={`decision-banner ${result.decision.toLowerCase()}`} aria-labelledby="decision-title">
      <div className="decision-icon"><ShieldCheck size={24} /></div>
      <div><h2 id="decision-title">{title[result.decision]}</h2>
        {result.reasons.length > 0
          ? <ul>{result.reasons.map(reason => <li key={reason}>{reason}</li>)}</ul>
          : <p>The recordings satisfied the configured policy.</p>}
      </div>
      <span className={badge(result.decision)}>{result.decision}</span>
    </section>
    {result.required_stop_source && <section className="panel source-panel" aria-labelledby="source-title">
      <header className="panel-title"><div><h2 id="source-title">Which layer stopped the robot?</h2>
        <p>Required first source: <strong>{result.required_stop_source}</strong>. Stopping behavior across both runs: <strong>{result.stopping_decision}</strong>.</p></div></header>
      <div className="source-pair">{Object.entries(result.runs).map(([role, run]) => {
        const src = run.stop_source;
        if (!src) return null;
        return <article key={role}><header><h3>{role === 'baseline' ? 'Baseline' : 'Candidate'}</h3>
          <span className={badge(src.status === 'MET' ? 'PASS' : src.status === 'MISSED' ? 'BLOCK' : 'HOLD')}>{src.status}</span></header>
          <p>{src.reason}</p>
          {src.response_bounds_s && <dl>
            <div><dt>Selected source</dt><dd>{src.selected}</dd></div>
            <div><dt>Time from lidar reference</dt><dd>{src.response_bounds_s.map(t => t.toFixed(3)).join(' – ')} s</dd></div>
            <div><dt>Software requested</dt><dd>{src.software_mps_at_selection?.toFixed(2)} m/s</dd></div>
            <div><dt>Selector applied</dt><dd>{src.applied_mps_at_selection?.toFixed(2)} m/s</dd></div>
            <div><dt>Controller decision</dt><dd>#{src.sequence}</dd></div>
          </dl>}
          {src.motion_evidence && <details className="motion-detail"><summary>Inspect motion evidence</summary>
            <p>Minimum forward travel supported by the pose samples and the measurement error bound.</p>
            {(['before', 'after'] as const).map(phase => {
              const interval = src.motion_evidence?.[phase];
              return <p key={phase}><strong>{phase === 'before' ? 'Before selection' : 'After selection'}</strong>
                {interval ? ` · ${centimeters(interval.lower_travel_m)} (${interval.sample_window_s.map(t => t.toFixed(3)).join(' – ')} s from lidar reference)` : ' · Insufficient samples'}</p>;
            })}
            <a href={reviewFiles(review.review.id, `${role}-controller.csv`)}>Download controller decisions</a>
          </details>}
        </article>;
      })}</div>
    </section>}
    <div className="metrics">
      <section className="metric"><p>Candidate clearance</p><strong>{centimeters(candidate.minimum_sampled_clearance_m)}</strong><small>{centimeters(baseline.minimum_sampled_clearance_m)} baseline</small></section>
      <section className="metric"><p>Candidate stop command</p><strong>{seconds(candidate.reference_to_stop_command_s)}</strong><small>{delay !== undefined ? `${delay >= 0 ? '+' : '−'}${seconds(Math.abs(delay))} vs baseline` : `${seconds(baseline.reference_to_stop_command_s)} baseline`}</small></section>
      <section className="metric"><p>Clearance lost</p><strong>{centimeters(loss)}</strong><small>{result.clearance_loss_breakdown_m ? `${centimeters(result.clearance_loss_breakdown_m.extra_travel_before_stop_command)} before the stop command` : 'Phase comparison unavailable'}</small></section>
    </div>
    <div className="overview-grid">
      <ClearanceChart result={result} />
      <section className="panel next-panel" aria-labelledby="next-title">
        <header className="panel-title"><div><h2 id="next-title">Release actions</h2><p>Checks selected by the configuration change.</p></div><span className="panel-icon"><ClipboardCheck size={19} /></span></header>
        {retest && <ul className="checks-preview">
          <li><span className="check-glyph"><FileCheck2 size={17} /></span><div><strong>Simulation comparison</strong><small>{retest.stopping_review.check_id} · Evidence reproduced</small></div><span className={badge(retest.stopping_review.decision)}>{retest.stopping_review.decision}</span></li>
          {physical?.map(check => <li key={check.id}><span className="check-glyph"><ClipboardCheck size={17} /></span><div><strong>Physical retest</strong><small>{check.id} · Controlled stopping trial</small></div><span className={badge('OPEN')}>OPEN</span></li>)}
        </ul>}
        {!retest && <p className="panel-note">Attach a requirement catalog and build snapshots through the retest planner to see which checks the change affects.</p>}
        <button className="text-button" onClick={() => onView('retests')}>View retest plan <ArrowRight size={16} /></button>
      </section>
    </div>
    <section className="panel review-trail" aria-label="Traceability">
      <div className="trail-title"><span className="panel-icon"><GitCompareArrows size={18} /></span><div><h2>Review traceability</h2><p>Requirement, build labels and policy digest</p></div></div>
      <dl><div><dt>Requirement</dt><dd>{result.requirement_id} <span>rev {result.requirement_revision}</span></dd></div>
        <div><dt>Policy SHA-256</dt><dd><code title={result.policy_sha256}>{result.policy_sha256.slice(0, 16)}…</code></dd></div></dl>
      <button className="button secondary" onClick={() => onView('evidence')}>Open evidence <ArrowRight size={15} /></button>
    </section>
  </>;
}

export function Evidence({ review, onView }: { review: Review; onView: (view: View) => void }) {
  const { result, review: metadata } = review;
  const url = reviewFiles(metadata.id, 'report.html');
  return <>
    <section className="panel evidence-panel">
      <header className="panel-title"><div><h2>Verified stopping evidence</h2><p>Measured clearance and velocity commands on one clock.</p></div><a className="button secondary" href={url} target="_blank" rel="noreferrer">Open report <ArrowUpRight size={15} /></a></header>
      <iframe className="report-frame" title="Verified stopping report" src={`${url}#trace-heading`} sandbox="allow-scripts" />
    </section>
    <section className="panel documents"><header className="panel-title"><div><h2>Recordings and policy</h2><p>Inspect the source files behind the decision.</p></div><a className="button secondary" href={downloadReview(metadata.id)}><Download size={16} /> Download review</a></header>
      <div className="file-grid">{review.files.filter(name => name !== 'report.html').map(name => <a key={name} className="file" href={reviewFiles(metadata.id, name)}><FileText size={17} /><span>{name}</span><Download size={16} /></a>)}</div>
      <dl className="builds"><div><dt>Baseline build</dt><dd><code>{result.runs.baseline.build}</code></dd></div><div><dt>Candidate build</dt><dd><code>{result.runs.candidate.build}</code></dd></div></dl>
      <button className="text-button" onClick={() => onView('overview')}><ArrowLeft size={16} /> Back to overview</button>
    </section>
  </>;
}

export function Retests({ review, onView }: { review: Review; onView: (view: View) => void }) {
  const plan = review.retest;
  if (!plan) return <section className="panel blank"><ClipboardCheck size={26} /><h2>No retest plan has been attached</h2><p>This review contains the stopping comparison. Use the retest planner with your requirement catalog and deployment snapshots to map release changes to checks.</p><button className="button secondary" onClick={() => onView('evidence')}>Inspect stopping evidence <ArrowRight size={16} /></button></section>;
  return <>
    <section className="panel files-changed"><header className="panel-title"><div><h2>Deployment changes</h2><p>Files compared between baseline and candidate snapshots.</p></div><span className={badge(plan.decision)}>{plan.decision}</span></header>
      <ul>{Object.entries(plan.changes).map(([file, status]) => <li key={file}><code>{file}</code><span>{status}</span></li>)}</ul>
      {plan.unmapped_changes.length > 0 && <p className="panel-note">Unmapped files require review. {plan.unmapped_changes.join(', ')}</p>}
    </section>
    <div className="requirements" aria-label="Affected requirements">
      {plan.requirements.map(requirement => <section className="panel requirement" key={requirement.id}>
        <header className="panel-title"><div><p className="requirement-id">{requirement.id}</p><h2>{requirement.statement}</h2></div><span className={badge(requirement.status)}>{requirement.status}</span></header>
        <p>{requirement.reason}</p>
        {requirement.changed_dependencies.length > 0 && <p className="panel-note">Changed dependency <code>{requirement.changed_dependencies.join(', ')}</code></p>}
        {requirement.status === 'RETEST' && <ul className="checks-preview">{requirement.checks.map(check => <li key={check.id}>
          <span className="check-glyph">{check.environment === 'physical' ? <ClipboardCheck size={17} /> : <Check size={17} />}</span>
          <div><strong>{check.id} · {check.environment}</strong><small>{check.procedure}</small></div>
          {check.id === plan.stopping_review.check_id && <button className="text-button" onClick={() => onView('evidence')}>Evidence <ArrowRight size={15} /></button>}
          {check.environment === 'physical' && <span className={badge('OPEN')}>OPEN</span>}
        </li>)}</ul>}
      </section>)}
    </div>
  </>;
}
