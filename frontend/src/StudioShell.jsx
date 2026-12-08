import { useMemo } from 'react';
import { validBellRange } from './timetable.js';
import { ArrowUpRight, BookOpen, CalendarDays, ChartNoAxesColumnIncreasing, ChevronRight, ClipboardList, FlaskConical, Layers3, Menu, Plus, ScanLine, ShieldCheck, UsersRound, X } from 'lucide-react';

export const pages = {
  timetable: { label: 'Timetable', title: 'Weekly timetable', icon: CalendarDays },
  requirements: { label: 'Requirements', title: 'Timetable requirements', icon: ClipboardList },
  rules: { label: 'Rules & verification', title: 'Rules & verification', icon: ShieldCheck },
  comparison: { label: 'Compare models', title: 'Model comparison', icon: ChartNoAxesColumnIncreasing },
};

const week = [
  ['monday', 'Monday', 'Mo'], ['tuesday', 'Tuesday', 'Tu'], ['wednesday', 'Wednesday', 'We'],
  ['thursday', 'Thursday', 'Th'], ['friday', 'Friday', 'Fr'],
];

function Brand() {
  return <span className="studio-brand"><span className="brand-symbol" aria-hidden="true"><i /><i /><i /></span><span>Trust<span className="brand-accent">Table</span></span></span>;
}

export function Sidebar({ page, onNavigate, verification, isExample, closeMenu, mobileOpen, navRef }) {
  const score = verification?.compliance;
  const verdict = { verified: 'Valid timetable', failed: 'Violations found', inconclusive: 'Inconclusive' }[verification?.status] || 'Not yet verified';
  return <aside id="studio-sidebar" role={mobileOpen ? 'dialog' : undefined} aria-modal={mobileOpen || undefined} aria-label="TrustTable menu" className={'studio-sidebar' + (mobileOpen ? ' mobile-open' : '')} ref={navRef}>
    <div className="sidebar-head"><a href="#timetable" aria-label="TrustTable timetable" onClick={e => { e.preventDefault(); onNavigate('timetable'); }}><Brand /></a>
      <button className="mobile-close icon-btn" aria-label="Close menu" onClick={closeMenu}><X size={20} /></button></div>
    <div className="sidebar-body">
      <div className="sidebar-caption">Workspace</div>
      <nav aria-label="Main navigation">{Object.entries(pages).map(([id, {label, icon: Icon}]) =>
        <a key={id} href={'#'+id} aria-current={page === id ? 'page' : undefined} onClick={e => {
          if (e.ctrlKey || e.metaKey || e.shiftKey || e.altKey) return;
          e.preventDefault(); onNavigate(id);
        }}><Icon size={19} aria-hidden="true" /><span>{label}</span></a>
      )}</nav>
    </div>
    <div className="sidebar-art" aria-hidden="true" />
    <div className="sidebar-foot"><button className="sidebar-verdict" onClick={() => onNavigate('rules')}>
      <span className="side-v-title"><ScanLine size={16} aria-hidden="true" />{isExample ? 'Example verification' : 'Timetable verification'}<ArrowUpRight size={14} aria-hidden="true" /></span>
      <strong>{verdict}</strong>
      {score && <><progress aria-label="Lesson compliance" value={score.compliant_lessons} max={score.required_lessons || 1} />
        <small>{score.compliant_lessons} of {score.required_lessons} lessons compliant</small></>}
    </button></div>
  </aside>;
}

export function Topbar({ page, runtime, runtimeFailed, onNew, busy, onOpenMenu, menuOpen, openerRef }) {
  const mode = runtime?.mode;
  const status = mode === 'live' ? 'Live AI' : mode === 'mock' ? 'Demo mode'
    : mode ? 'Model configured' : runtimeFailed ? 'Service unavailable' : 'Connecting…';
  return <header className="studio-topbar">
    <div className="topbar-path"><button className="mobile-toggle icon-btn" type="button" ref={openerRef} aria-controls="studio-sidebar" aria-expanded={menuOpen} aria-label="Open menu" onClick={onOpenMenu}><Menu size={21}/></button>
      <Layers3 size={18} aria-hidden="true" /><span className="topbar-product">TrustTable</span><ChevronRight size={13} aria-hidden="true" /><strong>{pages[page].label}</strong></div>
    <div className="topbar-actions"><span title={status} className={'mode-pill ' + (mode ? 'connected' : '')}><i />{status}</span>
      <button type="button" className="new-session" onClick={onNew} disabled={busy}><Plus size={16} aria-hidden="true" />New session</button></div>
  </header>;
}

const slotDaySpan = (slots = []) => {
  const days = week.filter(([key]) => slots.some(slot => slot.day === key));
  if (days.length === 5) return 'Monday – Friday';
  return days.map(([,label]) => label).join(', ');
};

export function PageHeading({ page, example, data, session, catalog, selectedModel, selectModel, busy, composing }) {
  const slots = data?.time_slots || [];
  const span = slotDaySpan(slots);
  let hours = '';
  if (slots.length && slots.every(slot => validBellRange(slot.start_time, slot.end_time))) {
    const first = slots.reduce((time, slot) => slot.start_time < time ? slot.start_time : time, slots[0].start_time);
    const last = slots.reduce((time, slot) => slot.end_time > time ? slot.end_time : time, slots[0].end_time);
    hours = first + '–' + last;
  }
  const title = composing && page === 'requirements' ? 'New session' : pages[page].title;
  return <div className="page-heading"><div><div className="heading-line"><h1 id="page-title" tabIndex="-1">{title}</h1>
    {example && ['timetable','rules'].includes(page) && <span className="example-pill"><FlaskConical size={13} aria-hidden="true" />Example</span>}</div>
    {page === 'timetable' && span && <p className="schedule-range"><CalendarDays size={15} aria-hidden="true" />{span}{hours && <><i />{hours}</>}</p>}</div>
    {session && !composing && ['timetable','rules'].includes(page) && <label className="global-model">Active model
      <select value={selectedModel} disabled={busy} onChange={e => selectModel(e.target.value)}>{catalog.map(m => <option key={m.model_id} value={m.model_id}>{m.label || m.model_id}</option>)}</select></label>}
  </div>;
}

export function Overview({ data, solution }) {
  const assigned = solution?.assignments;
  const counts = useMemo(() => {
    const slots = new Map((data?.time_slots || []).map(s => [s.slot_id, s.day]));
    const perDay = new Map();
    for (const lesson of assigned || []) {
      const day = slots.get(lesson.slot_id);
      perDay.set(day, (perDay.get(day) || 0) + 1);
    }
    return week.map(([key,label,short]) => ({label,short,count:perDay.get(key) || 0}));
  }, [data, assigned]);
  const max = Math.max(1, ...counts.map(d => d.count));
  const classes = data?.classes || [], subjects = data?.subjects || [], teachers = data?.teachers || [];
  return <section className="overview" aria-label="Timetable overview">
    <div className="metric lesson-metric"><div className="metric-content"><span className="metric-label"><BookOpen size={16} />Scheduled lessons</span><strong>{assigned?.length ?? '—'}</strong></div>
      {assigned && <div className="week-bars" role="img" aria-label={counts.map(d => d.label+' '+d.count).join(', ')}>{counts.map(d =>
        <span key={d.short} title={d.label+' · '+d.count+ (d.count === 1 ? ' lesson' : ' lessons')}><i style={{height: (d.count ? 8 + 27*d.count/max : 3)+'px'}} /><small>{d.short}</small></span>)}</div>}</div>
    <div className="metric"><div className="metric-content"><span className="metric-label"><UsersRound size={16} />Classes</span><strong>{data ? classes.length : '—'}</strong></div>
      {classes.length > 0 && <div className="class-tokens">{classes.slice(0,3).map(c => <span key={c.class_id} title={c.name}>{c.name}</span>)}{classes.length>3 && <span>+{classes.length-3}</span>}</div>}</div>
    <div className="metric"><div className="metric-content"><span className="metric-label"><Layers3 size={16} />Subjects</span><strong>{data ? subjects.length : '—'}</strong></div>
      {data && <div className="staff-count"><span className="staff-icon"><UsersRound size={16} /></span><span>{teachers.length} {teachers.length === 1 ? 'teacher' : 'teachers'}</span></div>}</div>
  </section>;
}
