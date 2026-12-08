import { useEffect, useRef, useState } from 'react';
import { ArrowLeft, ArrowRight, CalendarClock, CheckCircle2, CircleAlert, X } from 'lucide-react';
import { pages, Overview, PageHeading, Sidebar, Topbar } from './StudioShell.jsx';
import Timetable from './Timetable.jsx';
import WorkflowPanel, { ExtractionStatus } from './WorkflowPanel.jsx';
import { ComparisonPanel, RulesPanel, VerificationPanel } from './Insights.jsx';
import { request, useWorkflow } from './use-workflow.js';
import example from './example-week.json';

const previousRoutes = { orar: 'timetable', cerinte: 'requirements', reguli: 'rules', comparatie: 'comparison' };

function pageFromLocation() {
  const id = window.location.hash.slice(1);
  if (Object.hasOwn(previousRoutes, id)) return previousRoutes[id];
  return Object.hasOwn(pages, id) ? id : 'timetable';
}

export default function App() {
  const flow = useWorkflow();
  const [page, setPage] = useState(pageFromLocation);
  const [newForm, setNewForm] = useState(false);
  const [menuOpen, setMenuOpen] = useState(false);
  const navRef = useRef(null);
  const openerRef = useRef(null);
  const mainRef = useRef(null);
  const exampleMode = !flow.session;
  const data = exampleMode ? example.data : flow.workspace?.snapshot?.data || flow.workspace?.draft?.data;
  const solution = exampleMode ? example.solution : flow.workspace?.solution;
  const verification = exampleMode ? example.verification : flow.workspace?.verification;
  const evidence = exampleMode ? example.evidence : flow.workspace?.constraint_evidence;
  const composing = page === 'requirements' && (newForm || !flow.session);

  useEffect(() => {
    function normalizePreviousRoute() {
      const id = window.location.hash.slice(1);
      if (Object.hasOwn(previousRoutes, id)) window.history.replaceState(window.history.state, '', '#' + previousRoutes[id]);
    }
    normalizePreviousRoute();
    const changed = () => {
      normalizePreviousRoute();
      setPage(pageFromLocation());
      setMenuOpen(false);
      requestAnimationFrame(() => mainRef.current?.querySelector('h1')?.focus({preventScroll:true}));
    };
    window.addEventListener('hashchange', changed);
    return () => window.removeEventListener('hashchange', changed);
  }, []);

  useEffect(() => {
    document.title = pages[page].title + ' · TrustTable';
  }, [page]);

  useEffect(() => {
    if (!menuOpen) return;
    const sidebar = navRef.current;
    const close = sidebar.querySelector('.mobile-close');
    close.focus();
    function onKey(e) {
      if (e.key === 'Escape') { e.preventDefault(); closeMenu(); }
      if (e.key !== 'Tab') return;
      const items = Array.from(sidebar.querySelectorAll('a,button')).filter(el => el.getClientRects().length);
      const first = items[0], last = items.at(-1);
      if (e.shiftKey && document.activeElement === first) { e.preventDefault(); last.focus(); }
      else if (!e.shiftKey && document.activeElement === last) { e.preventDefault(); first.focus(); }
    }
    const media = window.matchMedia('(min-width: 861px)');
    const resized = e => { if (e.matches) setMenuOpen(false); };
    window.addEventListener('keydown', onKey);
    media.addEventListener('change', resized);
    const previous = document.body.style.overflow;
    document.body.style.overflow = 'hidden';
    return () => {
      window.removeEventListener('keydown', onKey);
      media.removeEventListener('change', resized);
      document.body.style.overflow = previous;
    };
  }, [menuOpen]);

  useEffect(() => {
    if (!flow.notice || flow.error) return;
    const id = window.setTimeout(flow.clearMessage, 5200);
    return () => clearTimeout(id);
  }, [flow.notice, flow.error]);

  function navigate(target) {
    setMenuOpen(false);
    if (page !== target) window.location.hash = target;
    else requestAnimationFrame(() => mainRef.current?.querySelector('h1')?.focus({preventScroll:true}));
    if (target !== 'requirements') setNewForm(false);
    window.scrollTo({top:0, behavior:'instant'});
  }

  function startNew() {
    if (!newForm) flow.prepareNew();
    setNewForm(true);
    navigate('requirements');
  }

  async function create() {
    if (await flow.onCreate()) setNewForm(false);
  }

  function closeMenu() {
    setMenuOpen(false);
    requestAnimationFrame(() => openerRef.current?.focus());
  }

  return <div className="studio-app">
    <a className="skip-link" href="#studio-main" onClick={e => { e.preventDefault(); mainRef.current?.focus(); }}>Skip to content</a>
    <Sidebar page={page} onNavigate={navigate} verification={verification} isExample={exampleMode} closeMenu={closeMenu} mobileOpen={menuOpen} navRef={navRef} />
    {menuOpen && <div className="menu-shade" onClick={closeMenu} aria-hidden="true" />}
    <div className="studio-body" inert={menuOpen || undefined}>
      <Topbar page={page} runtime={flow.runtime} runtimeFailed={flow.runtimeFailed} onNew={startNew} busy={flow.busy} onOpenMenu={() => setMenuOpen(true)} menuOpen={menuOpen} openerRef={openerRef}/>
      <main className="studio-main" id="studio-main" tabIndex="-1" ref={mainRef}>
        <PageHeading page={page} example={exampleMode} data={data} session={flow.session} catalog={flow.catalog} selectedModel={flow.selectedModel} selectModel={flow.onSelectModel} busy={flow.busy} composing={composing}/>
        {page !== 'requirements' && flow.extractingModels && <ExtractionStatus modelIds={flow.extractingModels} catalog={flow.catalog} />}
        {page === 'timetable' && <>
          <Overview data={data} solution={solution} />
          {solution ? <Timetable key={exampleMode ? 'example' : flow.session.session_id + flow.selectedModel} data={data} solution={solution} verification={verification}/> :
            <div className="calendar-empty"><CalendarClock size={34} aria-hidden="true" /><h2>{data ? 'Requirements are ready' : 'No timetable yet'}</h2><p>{data ? 'Open Requirements to generate a timetable for this model.' : 'Extract the classes, teachers and time slots from your description.'}</p><button className="studio-action" onClick={() => navigate('requirements')}>Open requirements <ArrowRight size={16}/></button></div>}
          {solution && !exampleMode && !verification && <button className="studio-action verify-next" disabled={flow.busy} onClick={flow.onVerify}><CheckCircle2 size={17}/>Verify timetable</button>}
        </>}
        {page === 'requirements' && <>
          {newForm && flow.session && <button className="return-button" onClick={() => setNewForm(false)} disabled={flow.busy}><ArrowLeft size={16}/>Back to current session</button>}
          <WorkflowPanel {...flow} session={composing ? null : flow.session} workspace={composing ? null : flow.workspace} onCreate={create} onShowCalendar={() => navigate('timetable')}/>
        </>}
        {page === 'rules' && <div className="rules-layout"><RulesPanel data={data} evidence={evidence} verification={verification}/>
          <div className="verification-column"><VerificationPanel verification={verification} data={data} evidence={evidence}/>
            {!exampleMode && !verification && <button className="studio-action" disabled={flow.busy} onClick={solution ? flow.onVerify : () => navigate('requirements')}>{solution ? 'Verify timetable' : 'Open requirements'}<ArrowRight size={16}/></button>}</div></div>}
        {page === 'comparison' && <ComparisonPanel session={flow.session} catalog={flow.catalog} busy={flow.busy} request={request} onStart={() => flow.session ? navigate('requirements') : startNew()}/>}
      </main>
    </div>
    {(flow.error || flow.notice) && <div className={'studio-toast' + (flow.error ? ' is-error':'')} role={flow.error ? 'alert' : 'status'}>
      {flow.error ? <CircleAlert size={18}/> : <CheckCircle2 size={18}/>}<span>{flow.error || flow.notice}</span><button aria-label="Dismiss notification" onClick={flow.clearMessage}><X size={15}/></button></div>}
  </div>;
}
