import { Activity, ChevronDown, CircleAlert, ClipboardCheck, Download, LayoutDashboard, LoaderCircle, Plus, ShieldCheck, X } from 'lucide-react';
import { StrictMode, useEffect, useRef, useState, type FormEvent, type RefObject } from 'react';
import { createRoot } from 'react-dom/client';
import { createReview, downloadReview, openReview, reviewIndex, type Review, type ReviewSummary, type View } from './api';
import { Evidence, Overview, Retests } from './ReviewViews';
import './styles.css';

const views = [
  { id: 'overview', label: 'Overview', icon: LayoutDashboard },
  { id: 'evidence', label: 'Evidence', icon: Activity },
  { id: 'retests', label: 'Retest plan', icon: ClipboardCheck },
] satisfies Array<{ id: View; label: string; icon: typeof Activity }>;

function startingView(): View {
  const match = views.find(view => window.location.hash === `#${view.id}`);
  return match?.id ?? 'overview';
}

function message(error: unknown) {
  return error instanceof Error ? error.message : 'An unexpected workspace error occurred.';
}

function NewComparison({ dialog, onCreated }: { dialog: RefObject<HTMLDialogElement | null>; onCreated: (id: string) => void }) {
  const [running, setRunning] = useState(false);
  const [error, setError] = useState('');

  async function submit(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    const form = event.currentTarget;
    setRunning(true);
    setError('');
    try {
      const inputs = new FormData(form);
      for (const name of ['baseline_controller', 'candidate_controller']) {
        const file = inputs.get(name);
        if (file instanceof File && !file.name) inputs.delete(name);
      }
      const response = await createReview(inputs);
      form.reset();
      dialog.current?.close();
      onCreated(response.id);
    } catch (error) {
      setError(message(error));
    } finally {
      setRunning(false);
    }
  }

  return <dialog ref={dialog} className="dialog" onCancel={event => { if (running) event.preventDefault(); }}
      onClose={() => setError('')} aria-labelledby="new-title">
    <form onSubmit={submit}>
      <div className="dialog-header"><div><h2 id="new-title">New stopping comparison</h2><p>Evaluate the same stopping case on two builds.</p></div><button className="icon-button" type="button" aria-label="Close comparison" disabled={running} onClick={() => dialog.current?.close()}><X size={19} /></button></div>
      <fieldset disabled={running}>
        <label>Review name<input name="title" required maxLength={100} autoComplete="off" placeholder="Warehouse stopping update" /></label>
        <div className="field-pair"><label>Baseline build<input name="baseline_build" required maxLength={180} autoComplete="off" /></label>
          <label>Candidate build<input name="candidate_build" required maxLength={180} autoComplete="off" /></label></div>
        <label>Baseline recording<input name="baseline" type="file" accept=".mcap" required /></label>
        <label>Candidate recording<input name="candidate" type="file" accept=".mcap" required /></label>
        <label>Acceptance policy<input name="policy" type="file" accept=".json,application/json" required /></label>
        <details className="controller-inputs"><summary>Controller evidence for a version 2 policy</summary>
          <label>Baseline controller export<input name="baseline_controller" type="file" accept=".csv,text/csv" /></label>
          <label>Candidate controller export<input name="candidate_controller" type="file" accept=".csv,text/csv" /></label>
          <p className="dialog-hint">Use the selector CSV from each run, up to 8 MiB. A missing export leaves its source check inconclusive.</p>
        </details>
      </fieldset>
      <p className="dialog-hint">Use standalone ROS 2 MCAP files up to 128 MiB each and a stopping policy.</p>
      {error && <p className="inline-error" role="alert"><CircleAlert size={17} />{error}</p>}
      <div className="dialog-actions"><button className="button secondary" type="button" onClick={() => dialog.current?.close()} disabled={running}>Cancel</button><button className="button primary" disabled={running}>{running && <LoaderCircle size={17} className="spin" />}{running ? 'Reviewing recordings…' : 'Run comparison'}</button></div>
    </form>
  </dialog>;
}

function App() {
  const dialog = useRef<HTMLDialogElement>(null);
  const [summaries, setSummaries] = useState<ReviewSummary[] | undefined>(undefined);
  const [version, setVersion] = useState('');
  const [navigationReport, setNavigationReport] = useState<string | null>(null);
  const [navigationRelease, setNavigationRelease] = useState<string | null>(null);
  const [selected, setSelected] = useState(new URLSearchParams(window.location.search).get('review') ?? '');
  const [view, setView] = useState<View>(startingView);
  const [review, setReview] = useState<Review | null>(null);
  const [indexError, setIndexError] = useState('');
  const [reviewError, setReviewError] = useState('');
  const [refresh, setRefresh] = useState(0);

  function navigate(id: string, target: View) {
    setSelected(id);
    setView(target);
    const url = new URL(window.location.href);
    if (id) url.searchParams.set('review', id);
    url.hash = target;
    window.history.replaceState(null, '', url);
  }

  useEffect(() => {
    const controller = new AbortController();
    setIndexError('');
    reviewIndex(controller.signal).then(data => {
      setSummaries(data.reviews);
      setVersion(data.tool_version);
      setNavigationReport(data.navigation_report ?? null);
      setNavigationRelease(data.navigation_release ?? null);
      setSelected(current => data.reviews.some(item => item.id === current) ? current : data.reviews[0]?.id ?? '');
    }).catch(error => { if (!controller.signal.aborted) setIndexError(message(error)); });
    return () => controller.abort();
  }, [refresh]);

  useEffect(() => {
    if (!selected) return;
    const controller = new AbortController();
    setReview(null);
    setReviewError('');
    openReview(selected, controller.signal).then(setReview).catch(error => {
      if (!controller.signal.aborted) setReviewError(message(error));
    });
    return () => controller.abort();
  }, [selected]);

  const current = review?.review.id === selected ? review : null;
  const error = indexError || reviewError;
  const loading = !error && (summaries === undefined || Boolean(selected && !current));
  const showView = (next: View) => navigate(selected, next);

  return <div className="workspace">
    <aside className="sidebar">
      <div className="brand"><span className="brand-mark"><ShieldCheck size={23} strokeWidth={2} /></span><div><strong>AMR Stop Gate</strong><span>Review workspace</span></div></div>
      <div className="review-picker">
        <label htmlFor="current-review">Release review</label>
        <div className="select-wrap"><select id="current-review" value={selected} disabled={!summaries?.length} onChange={event => navigate(event.target.value, 'overview')}>
          {!summaries?.length && <option value="">Select a review</option>}
          {summaries?.map(item => <option key={item.id} value={item.id}>{item.title}</option>)}
        </select><ChevronDown size={15} aria-hidden="true" /></div>
      </div>
      <nav className="navigation" aria-label="Review pages">
        {views.map(({ id, label, icon: Icon }) => <button type="button" key={id} aria-current={view === id ? 'page' : undefined} disabled={!selected} onClick={() => showView(id)}><Icon size={18} /><span>{label}</span></button>)}
      </nav>
      {navigationReport && <a className="nav-evidence-link" href={navigationReport}><Activity size={18} /> Nav2 mission comparison</a>}
      {navigationRelease && <a className="nav-evidence-link" href={navigationRelease}><ShieldCheck size={18} /> Signed release status</a>}
      <button className="new-button" onClick={() => dialog.current?.showModal()}><Plus size={17} /> New comparison</button>
      <footer className="sidebar-footer"><span className="connected" aria-hidden="true" /><div>Local workspace{version && <small>Verifier {version}</small>}</div></footer>
    </aside>

    <main className="content">
      <header className="page-header">
        <div><p className="page-context">{current?.review.example ? 'Recorded Gazebo example' : 'Release review'}</p><h1>{current?.review.title ?? 'Release review'}</h1><p>{current?.result.scenario ?? 'Review a robot software or configuration change.'}</p></div>
        {current && <a className="button secondary export-button" href={downloadReview(current.review.id)}><Download size={17} /> Download review</a>}
      </header>
      {error && <section className="panel blank" role="alert"><CircleAlert size={28} /><h2>Could not open the review</h2><p>{error}</p>
        <button className="button secondary" onClick={() => window.location.reload()}>Retry</button></section>}
      {loading && <div className="panel blank" role="status"><LoaderCircle className="spin" size={25} /> Reproducing the review from its recordings…</div>}
      {!error && !loading && !current && <section className="panel blank"><Activity size={28} /><h2>Start a stopping comparison</h2><p>Bring a baseline, a candidate and the acceptance policy you want to apply.</p><button className="button primary" onClick={() => dialog.current?.showModal()}><Plus size={17} /> New comparison</button></section>}
      {current && view === 'overview' && <Overview review={current} onView={showView} />}
      {current && view === 'evidence' && <Evidence review={current} onView={showView} />}
      {current && view === 'retests' && <Retests review={current} onView={showView} />}
    </main>
    <NewComparison dialog={dialog} onCreated={id => { navigate(id, 'overview'); setRefresh(current => current + 1); }} />
  </div>;
}

const root = document.getElementById('root');
if (!root) throw new Error('Workspace root is missing.');
createRoot(root).render(<StrictMode><App /></StrictMode>);
