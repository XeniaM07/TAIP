import { useEffect, useId, useMemo, useRef, useState, useSyncExternalStore } from 'react';
import { AlertTriangle, BookOpen, CalendarDays, Check, ChevronDown, ChevronLeft, ChevronRight, Clock3, DoorOpen, GraduationCap, List, SlidersHorizontal, UserRound, X } from 'lucide-react';
import { buildTimetable, DAY_NAMES, persistBellTimes, readBellTimes, subjectTone, validBellRange } from './timetable.js';
import { findingTitles } from './verification-labels.js';
import './timetable.css';

const mobileQuery = '(max-width: 700px)';
function subscribeLayout(onChange) {
  const media = window.matchMedia(mobileQuery);
  media.addEventListener('change', onChange);
  return () => media.removeEventListener('change', onChange);
}
const isMobile = () => window.matchMedia(mobileQuery).matches;
const rowLimit = 12;
const agendaLimit = 42;

function CalendarDialog({ title, children, onClose, tone }) {
  const ref = useRef(null);
  const titleId = useId();
  useEffect(() => {
    const dialog = ref.current;
    dialog.showModal();
    return () => dialog.close();
  }, []);
  return <dialog className={`tt-dialog ${tone == null ? '' : 'tt-tone-' + tone}`} ref={ref}
    aria-labelledby={titleId} onCancel={onClose} onClick={event => {
      if (event.target !== ref.current) return;
      const bounds = ref.current.getBoundingClientRect();
      if (event.clientX < bounds.left || event.clientX > bounds.right || event.clientY < bounds.top || event.clientY > bounds.bottom) onClose();
    }}>
    <div className="tt-dialog-title"><h3 id={titleId}>{title}</h3>
      <button type="button" className="tt-round" onClick={onClose} aria-label="Închide"><X size={19} aria-hidden="true" /></button>
    </div>
    {children}
  </dialog>;
}

function LessonDetail({ lesson, onClose }) {
  const { slot, time } = lesson;
  const day = DAY_NAMES[slot?.day];
  const issueList = lesson.issues;
  return <CalendarDialog title={lesson.subject} onClose={onClose} tone={lesson.tone}>
    <dl className="tt-details">
      <div><dt><Clock3 /> Interval</dt><dd>{day ? `${day}, ${time.label}` : `Interval necunoscut (${lesson.slotId})`}
        {time.local && <small>Sonerie configurată local</small>}</dd></div>
      <div><dt><GraduationCap /> Clasă</dt><dd>{lesson.className}</dd></div>
      <div><dt><UserRound /> Profesor</dt><dd>{lesson.teacher}</dd></div>
      <div><dt><DoorOpen /> Sală</dt><dd>{lesson.room}</dd></div>
    </dl>
    {issueList.length > 0 && <ul className="tt-issues">{issueList.map((issue, index) => {
      const title = findingTitles[issue.code] || 'Abatere la verificare';
      return <li className={issue.severity === 'soft' ? 'tt-soft' : 'tt-hard'} key={`${issue.code}-${index}`}>
        <AlertTriangle size={16} aria-hidden="true" /><div>
          <strong>{title}</strong><span>{issue.severity === 'soft' ? 'Preferință' : 'Regulă obligatorie'}</span>
          {issue.message && issue.message !== title && <details className="tt-diagnostic">
            <summary>Diagnostic tehnic</summary><span lang="en">{issue.message}</span>
          </details>}
        </div></li>;
    })}</ul>}
  </CalendarDialog>;
}

function BellDialog({ periods, values, onSave, onClose }) {
  const [form, setForm] = useState(values);
  const [error, setError] = useState('');
  function save(event) {
    event.preventDefault();
    const next = { ...values };
    for (const period of periods) {
      const { start = '', end = '' } = form[period] || {};
      if (!start && !end) delete next[period];
      else if (validBellRange(start, end)) next[period] = { start, end };
      else {
        setError(`Ora ${period} are nevoie de un început și un sfârșit ulterior.`);
        return;
      }
    }
    onSave(next);
  }
  function change(period, field, value) {
    setForm(current => ({ ...current, [period]: { ...current[period], [field]: value } }));
    setError('');
  }
  return <CalendarDialog title="Orele soneriei" onClose={onClose}>
    <p className="tt-dialog-copy">Alege orele afișate pe acest dispozitiv pentru perioadele fără interval confirmat.</p>
    <form onSubmit={save} className="tt-bell-form">
      <div className="tt-bell-matrix"><div className="tt-bell-row tt-bell-label" aria-hidden="true"><span>Perioadă</span><span>Început</span><span>Sfârșit</span></div>
        {periods.map(period => <div className="tt-bell-row" key={period}><strong>Ora {period}</strong>
          <input type="time" aria-label={`Început, ora ${period}`} value={form[period]?.start || ''} onChange={event => change(period, 'start', event.target.value)} />
          <input type="time" aria-label={`Sfârșit, ora ${period}`} value={form[period]?.end || ''} onChange={event => change(period, 'end', event.target.value)} />
        </div>)}</div>
      {error && <p className="tt-error" role="alert">{error}</p>}
      <div className="tt-dialog-actions"><button type="button" className="tt-tool" onClick={onClose}>Anulează</button>
        <button type="submit" className="tt-primary"><Check size={16} aria-hidden="true" /> Salvează orele</button></div>
    </form>
  </CalendarDialog>;
}

function LessonCard({ lesson, onSelect, inAgenda = false }) {
  const hasHard = lesson.issues.some(issue => issue.severity !== 'soft');
  return <button type="button" onClick={() => onSelect(lesson)}
    className={`tt-lesson tt-tone-${lesson.tone}${inAgenda ? ' tt-agenda-lesson' : ''}`}
    aria-label={`${lesson.subject}, ${lesson.className}, ${lesson.room}, ${DAY_NAMES[lesson.slot?.day] || ''} ${lesson.time.label}${lesson.issues.length ? ', cu observații de verificare' : ''}`}>
    <span className="tt-lesson-title">{lesson.subject}</span>
    <span className="tt-lesson-meta"><span>{lesson.className}</span><span className="tt-meta-sep" aria-hidden="true">·</span><span>{lesson.room}</span></span>
    {lesson.issues.length > 0 && <span className={`tt-issue-marker ${hasHard ? 'tt-hard' : 'tt-soft'}`}>
      <AlertTriangle size={12} aria-hidden="true" /> {hasHard ? 'Conflict' : 'Preferință'}</span>}
    {inAgenda && <ChevronRight className="tt-row-arrow" size={16} aria-hidden="true" />}
  </button>;
}

function CalendarCell({ cell, classFilter, localLabel, onSelect }) {
  if (!cell) return <td className="tt-outside" />;
  const matches = cell.lessons.filter(lesson => !classFilter || lesson.classId === classFilter);
  return <td>{localLabel && <div className="tt-cell-time">{cell.time.label}{cell.time.local && <small> · local</small>}</div>}
    {matches.slice(0, 2).map(lesson => <LessonCard key={lesson.key} lesson={lesson} onSelect={onSelect} />)}
    {matches.length > 2 && <details className="tt-simultaneous"><summary>Încă {matches.length - 2} lecții</summary>
      {matches.slice(2).map(lesson => <LessonCard key={lesson.key} lesson={lesson} onSelect={onSelect} />)}
    </details>}
  </td>;
}

function ClockRange({ time, period }) {
  if (!time?.start || !time?.end) return <span>{time?.label || `Ora ${period}`}</span>;
  return <>
    <span className="tt-sr-only">De la {time.start} până la {time.end}</span>
    <strong aria-hidden="true">{time.start}</strong><small aria-hidden="true">– {time.end}</small>
    {time.local && <small>local</small>}
  </>;
}

function WeekGrid({ model, classFilter, page, setPage, onSelect }) {
  const pageCount = Math.ceil(model.rows.length / rowLimit);
  const currentPage = Math.min(page, Math.max(0, pageCount - 1));
  const rows = model.rows.slice(currentPage * rowLimit, (currentPage + 1) * rowLimit);
  return <>
    <div className="tt-grid-scroll" role="region" aria-label="Orar săptămânal pe zile și ore" tabIndex={0}>
      <table className="tt-week" style={{ '--tt-cols': model.days.length }}>
        <thead><tr><th scope="col" className="tt-axis-head">Interval</th>
          {model.days.map(day => <th scope="col" key={day}>{DAY_NAMES[day]}</th>)}</tr></thead>
        <tbody>{rows.map(row => {
          const time = row.sharedTime;
          return <tr key={row.period}><th scope="row" className="tt-axis">
            <ClockRange time={time} period={row.period} />
          </th>
            {model.days.map(day => <CalendarCell key={day} cell={row.cells.get(day)} classFilter={classFilter} localLabel={!time} onSelect={onSelect} />)}
          </tr>;
        })}</tbody>
      </table>
    </div>
    {pageCount > 1 && <div className="tt-pages"><button type="button" className="tt-round" aria-label="Orele anterioare" disabled={!currentPage} onClick={() => setPage(currentPage - 1)}><ChevronLeft size={17} /></button>
      {currentPage + 1} / {pageCount}
      <button type="button" className="tt-round" aria-label="Orele următoare" disabled={currentPage + 1 >= pageCount} onClick={() => setPage(currentPage + 1)}><ChevronRight size={17} /></button></div>}
  </>;
}

function Agenda({ model, classFilter, limit, setLimit, onSelect }) {
  let total = 0;
  const groups = model.days.map(day => {
    const items = [];
    for (const row of model.rows) {
      for (const lesson of row.cells.get(day)?.lessons || []) {
        if (classFilter && lesson.classId !== classFilter) continue;
        if (++total <= limit) items.push(lesson);
      }
    }
    return { day, items };
  });
  return <div className="tt-agenda">
    {groups.filter(group => group.items.length > 0).map(({ day, items }) => <section key={day}>
      <h3>{DAY_NAMES[day]}</h3>
      {items.map(lesson => <div className="tt-agenda-entry" key={lesson.key}>
        <div className="tt-agenda-time"><ClockRange time={lesson.time} period={lesson.slot?.period} /></div>
        <LessonCard lesson={lesson} onSelect={onSelect} inAgenda />
      </div>)}
    </section>)}
    {!total && <p className="tt-empty-line">Nicio lecție programată în această selecție.</p>}
    {total > limit && <button className="tt-tool" type="button" onClick={() => setLimit(limit + agendaLimit)}>Afișează mai multe lecții ({total - limit})</button>}
  </div>;
}

export default function Timetable({ data, solution, verification }) {
  const mobile = useSyncExternalStore(subscribeLayout, isMobile, () => false);
  const [chosenView, setChosenView] = useState(null);
  const [classChoice, setClassChoice] = useState('');
  const [page, setPage] = useState(0);
  const [limit, setLimit] = useState(agendaLimit);
  const [selectedKey, setSelectedKey] = useState(null);
  const [bellEditor, setBellEditor] = useState(false);
  const [bellTimes, setBellTimes] = useState(readBellTimes);
  const [storageMessage, setStorageMessage] = useState('');
  const model = useMemo(() => buildTimetable(data, solution, verification, bellTimes), [data, solution, verification, bellTimes]);
  const classes = data?.classes || [];
  const classFilter = classes.some(item => item.class_id === classChoice) ? classChoice : '';
  const shown = model.lessons.filter(item => !classFilter || item.classId === classFilter);
  const visibleSubjects = new Set(shown.map(item => item.subjectId));
  const legend = (data?.subjects || []).filter(subject => visibleSubjects.has(subject.subject_id));
  const unplaced = model.unplaced.filter(item => !classFilter || item.classId === classFilter);
  const selectedLesson = selectedKey ? model.lessons.find(item => item.key === selectedKey) : null;
  const missingClocks = [...new Set((data?.time_slots || []).filter(slot => !slot.start_time && !slot.end_time).map(slot => slot.period))].sort((a, b) => a - b);
  const mode = chosenView || (mobile ? 'list' : 'week');
  const selectLesson = lesson => setSelectedKey(lesson.key);
  const headingId = useId();
  const classId = useId();
  return <section className="tt-panel" aria-labelledby={headingId}>
    <div className="tt-heading"><h2 id={headingId}>Lecțiile săptămânii</h2>
      {model.rows.length > 0 && <div className="tt-mode" role="group" aria-label="Vizualizare orar">
        <button type="button" aria-pressed={mode === 'week'} onClick={() => setChosenView('week')}><CalendarDays /> Calendar</button>
        <button type="button" aria-pressed={mode === 'list'} onClick={() => setChosenView('list')}><List /> Listă</button>
      </div>}
    </div>
    {data && (model.rows.length > 0 || model.lessons.length > 0) ? <>
      <div className="tt-toolbar">
        <label className="tt-class-filter" htmlFor={classId}><GraduationCap size={16} aria-hidden="true" />
          <select id={classId} aria-label="Filtrează după clasă" value={classFilter} onChange={event => { setClassChoice(event.target.value); setPage(0); setLimit(agendaLimit); }}>
            <option value="">Toate clasele</option>{classes.map(item => <option value={item.class_id} key={item.class_id}>{item.name}</option>)}
          </select><ChevronDown size={14} aria-hidden="true" /></label>
        <span className="tt-count" aria-live="polite">{shown.length} {shown.length === 1 ? 'lecție' : 'lecții'}</span>
        {missingClocks.length > 0 && <button type="button" className="tt-bell-button" onClick={() => setBellEditor(true)}><SlidersHorizontal size={15} /> Orele soneriei</button>}
      </div>
      {mode === 'week' && model.rows.length > 0 && <WeekGrid model={model} classFilter={classFilter} page={page} setPage={setPage} onSelect={selectLesson} />}
      {mode === 'list' && <Agenda model={model} classFilter={classFilter} limit={limit} setLimit={setLimit} onSelect={selectLesson} />}
      {unplaced.length > 0 && <section className="tt-unplaced"><h3><AlertTriangle size={15} /> Lecții fără interval recunoscut ({unplaced.length})</h3>
        {unplaced.slice(0, limit).map(lesson => <LessonCard key={lesson.key} lesson={lesson} onSelect={selectLesson} inAgenda />)}
        {unplaced.length > limit && <button className="tt-tool" type="button" onClick={() => setLimit(limit + agendaLimit)}>Afișează mai multe</button>}
      </section>}
      {legend.length > 0 && <ul className="tt-legend" aria-label="Discipline">{legend.map(subject =>
        <li key={subject.subject_id} className={`tt-tone-${subjectTone(subject.subject_id, data.subjects)}`}><i aria-hidden="true" />{subject.name}</li>)}</ul>}
    </> : <div className="tt-empty"><BookOpen size={24} aria-hidden="true" /><p>Orarul va apărea după generarea lecțiilor.</p></div>}
    {selectedLesson && <LessonDetail lesson={selectedLesson} onClose={() => setSelectedKey(null)} />}
    {bellEditor && <BellDialog periods={missingClocks} values={bellTimes} onSave={values => {
      setBellTimes(values);
      setStorageMessage(persistBellTimes(values) ? '' : 'Orele se păstrează doar cât timp pagina este deschisă.');
      setBellEditor(false);
    }} onClose={() => setBellEditor(false)} />}
    {storageMessage && <p className="tt-empty-line" role="status">{storageMessage}</p>}
  </section>;
}
