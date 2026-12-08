import { useMemo } from 'react';
import { validBellRange } from './timetable.js';
import { ArrowUpRight, BookOpen, CalendarDays, ChartNoAxesColumnIncreasing, ChevronRight, ClipboardList, FlaskConical, Layers3, Menu, Plus, ScanLine, ShieldCheck, UsersRound, X } from 'lucide-react';

export const pages = {
  orar: { label: 'Orar', title: 'Orar săptămânal', icon: CalendarDays },
  cerinte: { label: 'Cerințe', title: 'Cerințele orarului', icon: ClipboardList },
  reguli: { label: 'Reguli și verificare', title: 'Reguli și verificare', icon: ShieldCheck },
  comparatie: { label: 'Comparație', title: 'Comparația modelelor', icon: ChartNoAxesColumnIncreasing },
};

const week = [
  ['monday', 'Luni', 'Lu'], ['tuesday', 'Marți', 'Ma'], ['wednesday', 'Miercuri', 'Mi'],
  ['thursday', 'Joi', 'Jo'], ['friday', 'Vineri', 'Vi'],
];

function Brand() {
  return <span className="studio-brand"><span className="brand-symbol" aria-hidden="true"><i /><i /><i /></span><span>TAIP<span className="brand-dot">.</span></span></span>;
}

export function Sidebar({ page, onNavigate, verification, isExample, closeMenu, mobileOpen, navRef }) {
  const score = verification?.compliance;
  const verdict = { verified: 'Orar valid', failed: 'Încălcări găsite', inconclusive: 'Rezultat neconcludent' }[verification?.status] || 'De verificat';
  return <aside id="studio-sidebar" role={mobileOpen ? 'dialog' : undefined} aria-modal={mobileOpen || undefined} aria-label="Meniu TAIP Studio" className={'studio-sidebar' + (mobileOpen ? ' mobile-open' : '')} ref={navRef}>
    <div className="sidebar-head"><a href="#orar" aria-label="TAIP · Orar" onClick={e => { e.preventDefault(); onNavigate('orar'); }}><Brand /></a>
      <button className="mobile-close icon-btn" aria-label="Închide meniul" onClick={closeMenu}><X size={20} /></button></div>
    <div className="sidebar-body">
      <div className="sidebar-caption">Spațiu de lucru</div>
      <nav aria-label="Navigare principală">{Object.entries(pages).map(([id, {label, icon: Icon}]) =>
        <a key={id} href={'#'+id} aria-current={page === id ? 'page' : undefined} onClick={e => {
          if (e.ctrlKey || e.metaKey || e.shiftKey || e.altKey) return;
          e.preventDefault(); onNavigate(id);
        }}><Icon size={19} aria-hidden="true" /><span>{label}</span></a>
      )}</nav>
    </div>
    <div className="sidebar-art" aria-hidden="true" />
    <div className="sidebar-foot"><button className="sidebar-verdict" onClick={() => onNavigate('reguli')}>
      <span className="side-v-title"><ScanLine size={16} aria-hidden="true" />{isExample ? 'Verificarea exemplului' : 'Verificarea orarului'}<ArrowUpRight size={14} aria-hidden="true" /></span>
      <strong>{verdict}</strong>
      {score && <><progress aria-label="Conformitatea lecțiilor" value={score.compliant_lessons} max={score.required_lessons || 1} />
        <small>{score.compliant_lessons} din {score.required_lessons} lecții conforme</small></>}
    </button></div>
  </aside>;
}

export function Topbar({ page, runtime, runtimeFailed, onNew, busy, onOpenMenu, menuOpen, openerRef }) {
  const mode = runtime?.mode;
  const status = mode === 'live' ? 'AI live' : mode === 'mock' ? 'Mod demonstrativ'
    : mode ? 'Model configurat' : runtimeFailed ? 'Serviciu indisponibil' : 'Conectare…';
  return <header className="studio-topbar">
    <div className="topbar-path"><button className="mobile-toggle icon-btn" type="button" ref={openerRef} aria-controls="studio-sidebar" aria-expanded={menuOpen} aria-label="Deschide meniul" onClick={onOpenMenu}><Menu size={21}/></button>
      <Layers3 size={18} aria-hidden="true" /><span>Studio</span><ChevronRight size={13} aria-hidden="true" /><strong>{pages[page].label}</strong></div>
    <div className="topbar-actions"><span title={status} className={'mode-pill ' + (mode ? 'connected' : '')}><i />{status}</span>
      <button type="button" className="new-session" onClick={onNew} disabled={busy}><Plus size={16} aria-hidden="true" />Sesiune nouă</button></div>
  </header>;
}

const slotDaySpan = (slots = []) => {
  const days = week.filter(([key]) => slots.some(slot => slot.day === key));
  if (days.length === 5) return 'Luni – Vineri';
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
  const title = composing && page === 'cerinte' ? 'Sesiune nouă' : pages[page].title;
  return <div className="page-heading"><div><div className="heading-line"><h1 id="page-title" tabIndex="-1">{title}</h1>
    {example && ['orar','reguli'].includes(page) && <span className="example-pill"><FlaskConical size={13} aria-hidden="true" />Exemplu</span>}</div>
    {page === 'orar' && span && <p className="schedule-range"><CalendarDays size={15} aria-hidden="true" />{span}{hours && <><i />{hours}</>}</p>}</div>
    {session && !composing && ['orar','reguli'].includes(page) && <label className="global-model">Model activ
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
  return <section className="overview" aria-label="Rezumatul orarului">
    <div className="metric lesson-metric"><div className="metric-content"><span className="metric-label"><BookOpen size={16} />Lecții programate</span><strong>{assigned?.length ?? '—'}</strong></div>
      {assigned && <div className="week-bars" role="img" aria-label={counts.map(d => d.label+' '+d.count).join(', ')}>{counts.map(d =>
        <span key={d.short} title={d.label+' · '+d.count+' lecții'}><i style={{height: (d.count ? 8 + 27*d.count/max : 3)+'px'}} /><small>{d.short}</small></span>)}</div>}</div>
    <div className="metric"><div className="metric-content"><span className="metric-label"><UsersRound size={16} />Clase</span><strong>{data ? classes.length : '—'}</strong></div>
      {classes.length > 0 && <div className="class-tokens">{classes.slice(0,3).map(c => <span key={c.class_id} title={c.name}>{c.name}</span>)}{classes.length>3 && <span>+{classes.length-3}</span>}</div>}</div>
    <div className="metric"><div className="metric-content"><span className="metric-label"><Layers3 size={16} />Discipline</span><strong>{data ? subjects.length : '—'}</strong></div>
      {data && <div className="staff-count"><span className="staff-icon"><UsersRound size={16} /></span><span>{teachers.length} {teachers.length === 1 ? 'profesor' : 'profesori'}</span></div>}</div>
  </section>;
}
