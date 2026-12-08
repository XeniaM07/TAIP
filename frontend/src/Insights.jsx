import { useEffect, useMemo, useRef, useState } from 'react';
import {
  ArrowRight, BookOpen, ChartNoAxesColumnIncreasing, Check, ChevronDown, CircleAlert,
  CircleCheck, CircleHelp, Clock3, Info, Layers3, LockKeyhole,
  Quote, RefreshCw, ShieldCheck, SlidersHorizontal, Sparkles,
} from 'lucide-react';
import { comparisonRows, createLatestRequest } from './workflow-state.js';
import { RULE_TYPES } from './constraint-types.js';
import { DAY_NAMES, slotTime, subjectTone } from './timetable.js';
import { findingTitles } from './verification-labels.js';
import './insights.css';

const number = new Intl.NumberFormat('ro-RO', { maximumFractionDigits: 2 });
const valueLabel = (value) => Number.isFinite(value) ? number.format(value) : '—';

const verdicts = {
  verified: { label: 'Valid', title: 'Orar valid', tone: 'good', Icon: CircleCheck },
  failed: { label: 'Nevalid', title: 'Orarul are abateri', tone: 'hard', Icon: CircleAlert },
  inconclusive: { label: 'Neconcludent', title: 'Verificare neconcludentă', tone: 'soft', Icon: CircleHelp },
};
const stages = {
  PENDING: 'Neînceput', EXTRACTING: 'Extrage', DRAFT: 'Schiță',
  CONFIRMED: 'Confirmat', SOLVING: 'Generează', COMPLETED: 'Generat', FAILED: 'Eșuat',
};
const sourceLabels = {
  matched: 'Fragment identificat în enunț', unmatched: 'Fragment negăsit în enunț',
  edited: 'Regulă adăugată sau modificată manual', missing: 'Fragment din enunț indisponibil',
};

function dataIndex(data) {
  function index(items, key) {
    return new Map((items || []).map((item) => [item[key], item]));
  }
  return {
    classes: index(data?.classes, 'class_id'), subjects: index(data?.subjects, 'subject_id'),
    rooms: index(data?.rooms, 'room_id'), teachers: index(data?.teachers, 'teacher_id'),
    slots: index(data?.time_slots, 'slot_id'), requirements: index(data?.requirements, 'requirement_id'),
    rules: index(data?.constraints, 'constraint_id'),
  };
}

function slotName(id, lookup) {
  const slot = lookup.slots.get(id);
  return slot ? [DAY_NAMES[slot.day] || slot.day, slotTime(slot).label].filter(Boolean).join(' · ') : id;
}

function requirementName(id, lookup) {
  const req = lookup.requirements.get(id);
  if (!req) return id;
  return [lookup.subjects.get(req.subject_id)?.name || req.subject_id,
    lookup.classes.get(req.class_id)?.name || req.class_id].join(' · ');
}

function ruleDescription(rule, lookup) {
  const p = rule.parameters || {};
  const teacher = lookup.teachers.get(p.teacher_id)?.name || p.teacher_id || 'Toți profesorii';
  const schoolClass = lookup.classes.get(p.class_id)?.name || p.class_id || 'Toate clasele';
  switch (rule.type) {
    case 'teacher_unavailable':
    case 'teacher_preferred_slots': return teacher;
    case 'class_unavailable':
    case 'minimize_class_gaps':
    case 'balance_class_daily_load': return schoolClass;
    case 'room_unavailable': return lookup.rooms.get(p.room_id)?.name || p.room_id;
    case 'room_feature_required': return [requirementName(p.requirement_id, lookup), p.feature].filter(Boolean).join(' · ');
    case 'max_class_periods_per_day': return `${schoolClass} · maximum ${p.maximum} ${p.maximum === 1 ? 'oră' : 'ore'}/zi`;
    case 'minimize_teacher_gaps': return teacher;
    default: return rule.constraint_id;
  }
}

function RuleSource({ rule, status }) {
  const showQuote = rule.source_text && ['matched', 'unmatched'].includes(status);
  return <div className="ins-source">
    <span><Quote size={14} aria-hidden="true" /> {sourceLabels[status] || sourceLabels.missing}</span>
    {showQuote && <blockquote>{rule.source_text}</blockquote>}
  </div>;
}

function Severity({ severity }) {
  const mandatory = severity === 'hard';
  const Icon = mandatory ? LockKeyhole : Sparkles;
  return <span className={`ins-pill ins-${mandatory ? 'hard' : 'soft'}`}>
    <Icon size={13} aria-hidden="true" />{mandatory ? 'Obligatorie' : 'Preferință'}
  </span>;
}

export function RulesPanel({ data, evidence, verification }) {
  const lookup = useMemo(() => dataIndex(data), [data]);
  const rules = data?.constraints || [];
  const counts = useMemo(() => {
    const byId = new Map();
    for (const violation of verification?.violations || []) {
      if (violation.constraint_id) byId.set(violation.constraint_id, (byId.get(violation.constraint_id) || 0) + 1);
    }
    return byId;
  }, [verification]);
  return <section className="ins-panel">
    <header className="ins-heading">
      <span className="ins-heading-icon"><SlidersHorizontal aria-hidden="true" /></span>
      <h2>Reguli de planificare</h2>
    </header>
    {rules.length > 0 ? <ul className="ins-rules">{rules.map((rule) => {
      const slots = (rule.parameters?.slot_ids || []).map((id) => slotName(id, lookup));
      const count = counts.get(rule.constraint_id);
      return <li key={rule.constraint_id}>
        <details className={`ins-rule ins-edge-${rule.severity}`}>
          <summary>
            <span className="ins-rule-text">
              <strong>{RULE_TYPES[rule.type]?.title || rule.type}</strong>
              <span>{ruleDescription(rule, lookup)}</span>
            </span>
            <Severity severity={rule.severity} />
            <ChevronDown className="ins-chevron" size={16} aria-hidden="true" />
          </summary>
          <div className="ins-details">
            {slots.length > 0 && <div className="ins-slots">{slots.map((label, index) => <span key={index}><Clock3 size={13} aria-hidden="true" />{label}</span>)}</div>}
            {rule.severity === 'soft' && <p>Pondere {valueLabel(rule.weight)}</p>}
            {count > 0 && <p>{count === 1 ? 'O abatere identificată' : `${count} abateri identificate`}</p>}
            <RuleSource rule={rule} status={evidence?.[rule.constraint_id]} />
          </div>
        </details>
      </li>;
    })}</ul> : <p className="ins-empty">{data ? 'Schița nu conține reguli suplimentare.' : 'Regulile apar după extragerea cerințelor.'}</p>}
    <details className="ins-automatic">
      <summary><ShieldCheck size={17} aria-hidden="true" />Verificări automate<ChevronDown className="ins-chevron" size={16} aria-hidden="true" /></summary>
      <ul>{['Alocarea fiecărei lecții o singură dată', 'Suprapuneri între clase, profesori și săli', 'Capacitatea sălilor'].map((text) => <li key={text}><Check size={14} aria-hidden="true" />{text}</li>)}</ul>
    </details>
  </section>;
}

function Finding({ finding, data, lookup, evidence }) {
  const rule = lookup.rules.get(finding.constraint_id);
  const title = findingTitles[finding.code] || RULE_TYPES[rule?.type]?.title
    || (finding.code?.startsWith('snapshot.') ? 'Date nevalide în versiunea confirmată' : 'Abatere la verificare');
  return <details className="ins-finding">
    <summary>
      <Severity severity={finding.severity} />
      <strong>{title}</strong><ChevronDown className="ins-chevron" size={16} aria-hidden="true" />
    </summary>
    <div className="ins-details">
      {rule && <p>{ruleDescription(rule, lookup)}</p>}
      {finding.message && finding.message !== title && <p>{finding.message}</p>}
      {rule && <RuleSource rule={rule} status={evidence?.[rule.constraint_id]} />}
      {finding.lessons?.length > 0 && <ul className="ins-lessons">{finding.lessons.map((lesson, i) => {
        const req = lookup.requirements.get(lesson.requirement_id);
        const tone = subjectTone(req?.subject_id, data?.subjects || []);
        return <li key={`${lesson.requirement_id}-${lesson.occurrence}-${i}`} className={`tt-tone-${tone}`}>
          <BookOpen size={15} aria-hidden="true" /><div>
            <strong>{requirementName(lesson.requirement_id, lookup)}</strong>
            <span>{slotName(lesson.slot_id, lookup)} · {lookup.rooms.get(lesson.room_id)?.name || lesson.room_id}</span>
          </div>
        </li>;
      })}</ul>}
    </div>
  </details>;
}

export function VerificationPanel({ verification, data, evidence }) {
  const lookup = useMemo(() => dataIndex(data), [data]);
  const [detailLimit, setDetailLimit] = useState(8);
  const { Icon, tone, title } = verdicts[verification?.status] || { Icon: ShieldCheck, title: 'Verificare în așteptare', tone: 'neutral' };
  const findings = verification?.violations || [];
  const compliance = verification?.compliance;
  const hardCount = findings.filter((v) => v.severity === 'hard').length;
  return <section className="ins-panel">
    <header className="ins-heading"><span className="ins-heading-icon"><ShieldCheck aria-hidden="true" /></span>
      <h2>Verificarea orarului</h2>
    </header>
    {verification ? <>
      <div className={`ins-verdict ins-${tone}`}>
        <Icon size={21} aria-hidden="true" /><strong>{title}</strong>
      </div>
      <div className="ins-score">
        <div><h3>Lecții conforme</h3>
          <p>{compliance ? `${compliance.compliant_lessons} din ${compliance.required_lessons} lecții` : 'Procent indisponibil'}</p>
        </div>
        {Number.isFinite(compliance?.percentage) && <span className="ins-percent">{valueLabel(compliance.percentage)}<small>%</small></span>}
      </div>
      {Number.isFinite(compliance?.percentage) && <progress className="ins-progress" aria-label="Procent de lecții conforme" max="100" value={compliance.percentage} />}
      <dl className="ins-stats">
        <div><dt>Abateri de la reguli stricte</dt><dd>{valueLabel(hardCount)}</dd></div>
        <div><dt>Abateri de la preferințe</dt><dd>{valueLabel(findings.length - hardCount)}</dd></div>
        <div><dt>Penalizare</dt><dd>{valueLabel(verification.soft_penalty)}</dd></div>
      </dl>
      {verification.notes?.length > 0 && <ul className="ins-notes">{verification.notes.map((note) => <li key={note}><Info aria-hidden="true" size={15} />{note}</li>)}</ul>}
      {findings.length > 0 && <div className="ins-findings"><h3>Abateri identificate</h3>{findings.slice(0, detailLimit).map((finding, i) =>
        <Finding key={`${verification.solution_id}-${finding.code}-${i}`} finding={finding} data={data} lookup={lookup} evidence={evidence} />)}
        {detailLimit < findings.length && <button className="ins-button" onClick={() => setDetailLimit((n) => n + 8)}>Mai multe abateri</button>}
      </div>}
    </> : <p className="ins-empty">Generează un orar și verifică-l din secțiunea Cerințe.</p>}
  </section>;
}

function duration(value) {
  if (!Number.isFinite(value)) return '—';
  return value >= 1000 ? `${valueLabel(value / 1000)} s` : `${valueLabel(value)} ms`;
}

function TimingBreakdown({ row }) {
  const parts = [
    { label: 'Extracție', value: row.extraction_duration_ms },
    { label: 'Generare', value: row.solving_duration_ms },
    { label: 'Verificare', value: row.verification_duration_ms },
  ];
  if (!parts.some(({ value }) => Number.isFinite(value))) return null;
  const total = parts.reduce((sum, { value }) => sum + (value || 0), 0);
  return <details className="ins-timing">
    <summary><Clock3 size={14} aria-hidden="true" />Durată pe etapă<ChevronDown className="ins-chevron" size={16} aria-hidden="true" /></summary>
    {total > 0 && <div className="ins-bars" aria-hidden="true">{parts.map((part, i) =>
      <span key={part.label} className={`ins-bar-${i}`} style={{ width: `${100 * (part.value || 0) / total}%` }} />)}</div>}
    <dl>{parts.map((part, i) => <div key={part.label}><dt><i className={`ins-bar-${i}`} />{part.label}</dt><dd>{duration(part.value)}</dd></div>)}</dl>
  </details>;
}

function ModelResult({ row, workspace, showF1 }) {
  const verdict = verdicts[row.verification_status];
  const hasDraft = Boolean(workspace?.draft || row.proposal_id);
  const VerdictIcon = verdict?.Icon || Clock3;
  return <article className="ins-model">
    <header><span className="ins-model-icon"><Layers3 size={19} aria-hidden="true" /></span><div><h3>{row.label}</h3>
      <span>{stages[row.status] || row.status}</span></div></header>
    <div className={`ins-result ins-${verdict?.tone || 'neutral'}`}><VerdictIcon size={16} aria-hidden="true" />{verdict?.label || 'Neverificat'}</div>
    <dl className="ins-metrics">
      <div><dt>Corecții</dt><dd>{valueLabel(hasDraft ? row.edit_count : null)}</dd></div>
      <div><dt>Abateri de la reguli stricte</dt><dd>{valueLabel(verdict ? row.hard_violation_count : null)}</dd></div>
      <div><dt>Penalizare</dt><dd>{valueLabel(verdict ? row.soft_penalty : null)}</dd></div>
      {showF1 && <div><dt>Scor F1 al extracției</dt><dd>{valueLabel(row.extraction_constraints?.f1)}</dd></div>}
      <div><dt>Durată totală</dt><dd>{duration(row.total_duration_ms)}</dd></div>
    </dl>
    <TimingBreakdown row={row} />
    {row.failure && <p className="ins-model-error"><CircleAlert size={16} aria-hidden="true" />{row.failure.message}</p>}
  </article>;
}

function SessionComparison({ session, catalog, busy, request }) {
  const [loaded, setLoaded] = useState(null);
  const [error, setError] = useState('');
  const [loading, setLoading] = useState(true);
  const [revision, setRevision] = useState(0);
  const requests = useRef(null);
  const refreshing = useRef(false);
  if (!requests.current) requests.current = createLatestRequest();
  useEffect(() => {
    const ticket = requests.current.begin();
    refreshing.current = true;
    setLoading(true);
    setError('');
    request(`/sessions/${encodeURIComponent(session.session_id)}/compare`, { signal: ticket.signal })
      .then((result) => { if (ticket.isCurrent()) setLoaded({ session, result }); })
      .catch((err) => { if (ticket.isCurrent() && err.name !== 'AbortError') setError(err.message); })
      .finally(() => { if (ticket.isCurrent()) { refreshing.current = false; setLoading(false); } });
    return () => requests.current.cancel();
  }, [session, revision, request]);
  const result = loaded?.session === session ? loaded.result : null;
  const rows = comparisonRows(catalog, session, result);
  const report = result?.report;
  const showF1 = rows.some((row) => Number.isFinite(row.extraction_constraints?.f1));
  const snapshots = Object.values(session.models || {}).filter((m) => m.snapshot);
  const notes = report?.notes || [];
  const otherNotes = notes.filter((note) => !note.startsWith('No reference interpretation')
    && !note.startsWith('Runs use different confirmed snapshots') && note !== 'No model runs were recorded for this comparison.');
  function refresh() {
    if (busy || refreshing.current) return;
    refreshing.current = true;
    setRevision((value) => value + 1);
  }
  return <section className="ins-panel ins-comparison">
    <header className="ins-heading"><span className="ins-heading-icon"><ChartNoAxesColumnIncreasing aria-hidden="true" /></span><h2>Rezultate pe model</h2>
      <button className="ins-button ins-refresh" onClick={refresh} disabled={loading || busy}><RefreshCw size={15} aria-hidden="true" />Actualizează</button>
    </header>
    {error && <p className="ins-model-error" role="alert"><CircleAlert size={16} aria-hidden="true" />{error}</p>}
    {loading && <p role="status" className="ins-loading">Se încarcă rezultatele…</p>}
    <div className="ins-models" aria-busy={loading}>{rows.map((row) => <ModelResult key={row.model_id} row={row} workspace={session.models?.[row.model_id]} showF1={showF1} />)}</div>
    {report && <div className="ins-comparison-notes"><Info size={16} aria-hidden="true" /><div>
      <p>{snapshots.length < 2 ? 'Confirmă schițele a cel puțin două modele pentru a compara versiunile.'
        : new Set(snapshots.map((m) => m.snapshot.snapshot_id)).size > 1
          ? 'Modelele folosesc versiuni confirmate separat. Fiecare rezultat se referă la propria versiune.'
          : 'Modelele confirmate folosesc aceeași versiune a cerințelor.'}</p>
      {notes.some((note) => note.startsWith('No reference interpretation')) && <p>Scorul F1 necesită o referință etichetată pentru acest enunț.</p>}
      {otherNotes.map((note) => <p key={note}>{note}</p>)}
    </div></div>}
  </section>;
}

export function ComparisonPanel({ session, catalog, busy, request, onStart }) {
  if (session) return <SessionComparison session={session} catalog={catalog} busy={busy} request={request} />;
  return <section className="ins-panel ins-no-session">
    <span className="ins-empty-icon"><ChartNoAxesColumnIncreasing size={27} aria-hidden="true" /></span>
    <h2>Compară rezultatele modelelor</h2>
    <p>Începe o sesiune pentru a compara verificările, corecțiile și timpii de generare.</p>
    {onStart && <button className="ins-button ins-primary" onClick={onStart}>Începe o sesiune<ArrowRight size={16} aria-hidden="true" /></button>}
  </section>;
}
