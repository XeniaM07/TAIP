import { useId, useMemo, useState } from 'react';
import { ArrowRight, BookOpen, CalendarDays, Check, CheckCheck, ChevronDown, CircleAlert, Clock3, Code2, FileText, Layers3, LoaderCircle, Pencil, RefreshCw, Save, ScanText, ShieldCheck, Sparkles } from 'lucide-react';
import { DAY_NAMES } from './timetable.js';
import ConstraintEditor from './ConstraintEditor.jsx';
import './workflow-panel.css';

const numberFormat = new Intl.NumberFormat('ro-RO', { maximumFractionDigits: 3 });
const number = (value) => Number.isFinite(value) ? numberFormat.format(value) : '—';
const statuses = {
  PENDING: 'În așteptare', DRAFT: 'În revizuire', CONFIRMED: 'Confirmat',
  EXTRACTING: 'În extragere', SOLVING: 'În generare', COMPLETED: 'Generat', FAILED: 'Necesită atenție',
};
const stages = ['Descriere', 'Revizuire', 'Generare', 'Verificare'];
const groups = {
  requirements: ['Lecții', 'requirement_id'], constraints: ['Reguli', 'constraint_id'], time_slots: ['Intervale', 'slot_id'],
  classes: ['Clase', 'class_id'], teachers: ['Profesori', 'teacher_id'],
  rooms: ['Săli', 'room_id'], subjects: ['Discipline', 'subject_id'],
};
const failureMessages = {
  timeout: 'Modelul nu a răspuns în timpul disponibil.',
  network_error: 'Conexiunea cu furnizorul a fost întreruptă.',
  rate_limit: 'Furnizorul a atins limita de solicitări.',
  local_rate_limit: 'Bugetul de solicitări al modelului a fost atins.',
  admission_unavailable: 'Cotele nu pot fi verificate momentan.',
  provider_unavailable: 'Furnizorul este temporar indisponibil.',
  coordinator_busy: 'Alte solicitări sunt în curs.',
  configuration_error: 'Configurația furnizorului necesită verificare.',
  auth_error: 'Furnizorul a respins datele de autentificare.',
  permission_denied: 'Contul nu are acces la modelul ales.',
  model_unavailable: 'Modelul configurat este indisponibil.',
  quota_exceeded: 'Cota contului de furnizor a fost epuizată.',
  request_budget_exceeded: 'Cererea depășește bugetul de tokeni.',
  invalid_json: 'Modelul a returnat un răspuns JSON invalid.',
  invalid_schema: 'Răspunsul modelului nu respectă structura orarului.',
  invalid_envelope: 'Furnizorul a trimis un răspuns cu un format neașteptat.',
  incomplete_response: 'Răspunsul modelului este incomplet.',
  output_truncated: 'Răspunsul modelului a depășit limita de lungime.',
  provider_refusal: 'Furnizorul a refuzat solicitarea.',
  provider_error: 'Furnizorul a semnalat o eroare.',
  http_error: 'Furnizorul a respins solicitarea.',
  unsupported_encoding: 'Formatul răspunsului nu este acceptat.',
  response_too_large: 'Răspunsul depășește dimensiunea acceptată.',
  input_too_large: 'Datele depășesc dimensiunea acceptată.',
  resource_limit: 'Orarul depășește limitele de procesare.',
  model_mismatch: 'Răspunsul aparține altui model sau altei versiuni.',
  invalid_request: 'Datele trimise modelului sunt invalide.',
  invalid_response: 'Răspunsul modelului nu corespunde acestei operații.',
  unexpected_error: 'Operația nu a putut fi finalizată.',
};
const quotaWarnings = {
  'Configured minute request budget is near its limit.': 'Te apropii de limita de solicitări pe minut.',
  'Configured daily request budget is near its limit.': 'Te apropii de limita zilnică de solicitări.',
  'Configured minute token budget is near its limit.': 'Te apropii de limita de tokeni pe minut.',
  'Configured concurrent request budget is near its limit.': 'Aproape toate solicitările simultane disponibile sunt ocupate.',
  'Quota information is temporarily unavailable.': 'Informațiile despre cote sunt temporar indisponibile.',
};

function Button({ icon: Icon, children, primary = false, ...props }) {
  return <button type="button" className={'wf-button' + (primary ? ' wf-button-primary' : '')} {...props}>
    {Icon && <Icon aria-hidden="true" size={16} />}<span>{children}</span>
  </button>;
}

function Progress({ workspace, session }) {
  let current = 0;
  if (session) current = 1;
  if (workspace?.snapshot) current = 2;
  if (workspace?.solution) current = 3;
  const complete = Boolean(workspace?.verification);
  return <ol className="wf-progress" aria-label="Etapele orarului">
    {stages.map((label, index) => {
      const done = index < current || complete;
      return <li key={label} data-state={done ? 'done' : index === current ? 'current' : 'next'} aria-current={!done && index === current ? 'step' : undefined}>
        <span className="wf-step-dot" aria-hidden="true">{done ? <Check size={13} strokeWidth={2.8} /> : index + 1}</span>
        <span>{label}{done && <span className="wf-sr">, finalizată</span>}</span>
      </li>;
    })}
  </ol>;
}

function PromptEditor({ prompt, runtime, catalog, busy, onPromptChange, onCreate, onReload }) {
  const id = useId();
  const bytes = useMemo(() => new TextEncoder().encode(prompt).length, [prompt]);
  const tooLarge = bytes > 16384;
  return <section className="wf-card wf-composer">
    <div className="wf-title"><span className="wf-symbol"><FileText size={22} aria-hidden="true" /></span><h2><label htmlFor={id}>Descrierea orarului</label></h2></div>
    <p className="wf-helper" id={id + '-hint'}>Introdu clasele, profesorii, sălile și intervalele disponibile.</p>
    <textarea id={id} className="wf-prompt" value={prompt} onChange={(event) => onPromptChange(event.target.value)} disabled={busy}
      maxLength={20000} aria-invalid={tooLarge} aria-describedby={id + (tooLarge ? '-limit' : '-hint')} rows={6}
      placeholder="Clasa a IX-a A are 28 de elevi și două lecții de matematică pe săptămână…" />
    {tooLarge && <p className="wf-alert" id={id + '-limit'}>Descrierea depășește limita de 16.384 de octeți. Scurteaz-o pentru a continua.</p>}
    <div className="wf-actions">
      <Button primary icon={busy ? LoaderCircle : ArrowRight} disabled={busy || tooLarge || !prompt.trim() || !runtime || !catalog.length} onClick={onCreate}>Creează sesiunea</Button>
      {runtime?.mode === 'mock' && runtime.demo_prompt && prompt !== runtime.demo_prompt &&
        <Button icon={FileText} disabled={busy} onClick={() => onPromptChange(runtime.demo_prompt)}>Folosește enunțul demo</Button>}
      {!runtime && <Button icon={RefreshCw} disabled={busy} onClick={onReload}>Reîncarcă modelele</Button>}
    </div>
    {runtime?.mode === 'mock' && <p className="wf-footnote">În modul demo, extragerea automată folosește enunțul demonstrativ.</p>}
  </section>;
}

function ModelUsage({ model, lastAttempt, runtimeWarning, cooldown }) {
  const { quota, limits } = model || {};
  const { invocation } = lastAttempt || {};
  const usage = invocation?.usage;
  const warnings = (model?.warnings || []).filter((warning) => !warning.startsWith('Provider cooldown'));
  if (!quota && !lastAttempt && !runtimeWarning && !warnings.length && !cooldown) return null;
  const facts = [];
  if (quota) {
    facts.push(['Solicitări / minut', number(quota.requests_in_minute) + ' / ' + number(limits?.requests_per_minute)],
      ['Solicitări / zi', number(quota.requests_in_day) + ' / ' + number(limits?.requests_per_day)],
      ['Tokeni / minut', number(quota.tokens_in_minute) + ' / ' + number(limits?.tokens_per_minute)],
      ['Solicitări active', number(quota.in_flight)]);
  }
  if (lastAttempt) {
    facts.push(['Ultima operație', lastAttempt.operation === 'extract' ? 'Extragere' : 'Generare'],
      ['Model', invocation?.returned_model_id || invocation?.requested_model_id || lastAttempt.model_id],
      ['Durată', number(lastAttempt.duration_ms) + ' ms']);
  }
  if (usage) {
    facts.push(['Tokeni intrați / ieșiți', number(usage.input_tokens) + ' / ' + number(usage.output_tokens)], ['Total tokeni', number(usage.total_tokens)]);
    if (Number.isFinite(usage.cost_usd)) facts.push(['Cost raportat', String(usage.cost_usd) + ' USD']);
  }
  return <div className="wf-usage">
    {cooldown > 0 && <p className="wf-alert"><Clock3 size={16} /> Modelul este în pauză încă {cooldown} s.</p>}
    {runtimeWarning && <p className="wf-alert">Consumul modelului nu a putut fi actualizat.</p>}
    {warnings.map((warning) => <p className="wf-alert" key={warning}>{quotaWarnings[warning] || warning}</p>)}
    {facts.length > 0 && <details className="wf-disclosure">
      <summary><span>Activitatea modelului</span><ChevronDown size={16} /></summary>
      <dl className="wf-facts">{facts.map(([name, value]) => <div key={name}><dt>{name}</dt><dd>{value}</dd></div>)}</dl>
    </details>}
  </div>;
}

function ExtractionNotes({ workspace }) {
  const missing = workspace?.proposal?.missing_information || [];
  const unsupported = workspace?.proposal?.unsupported_requirements || [];
  if (!missing.length && !unsupported.length) return null;
  return <div className="wf-alert wf-notes">
    <CircleAlert aria-hidden="true" size={18} />
    <div>{missing.length > 0 && <><strong>Informații lipsă</strong><ul>{missing.map((item, index) =>
      <li key={index}>{item.code === 'MOCK_FIXTURE_ONLY' ? 'Completează manual datele în editorul JSON sau folosește enunțul demo într-o sesiune nouă.' : item.message}</li>)}</ul></>}
    {unsupported.length > 0 && <><strong>Cerințe nesuportate</strong><ul>{unsupported.map((text, index) => <li key={index}>{text}</li>)}</ul></>}</div>
  </div>;
}

function rowsOf(data, group) {
  return Array.isArray(data?.[group]) ? data[group].filter((row) => row && typeof row === 'object' && !Array.isArray(row)) : [];
}

function textOf(value) {
  return typeof value === 'string' || typeof value === 'number' ? String(value) : '';
}

function ReviewGrid({ data, disabled, onChange }) {
  const [group, setGroup] = useState('requirements');
  const [editing, setEditing] = useState(false);
  const [selectedDay, setSelectedDay] = useState('');
  const [page, setPage] = useState(0);
  const id = useId();
  const tables = useMemo(() => Object.fromEntries(Object.keys(groups).map((name) => [name, rowsOf(data, name)])), [data]);
  const byId = useMemo(() => Object.fromEntries(Object.entries(tables).map(([name, rows]) =>
    [name, new Map(rows.map((item) => [item[groups[name][1]], textOf(item.name)]))])), [tables]);
  const times = group === 'time_slots';
  const days = Object.keys(DAY_NAMES).filter((day) => tables.time_slots.some((slot) => slot.day === day));
  const day = days.includes(selectedDay) ? selectedDay : days[0];
  const rows = times && day ? tables.time_slots.filter((slot) => slot.day === day) : tables[group];
  const pageSize = 20;
  const pages = Math.ceil(rows.length / pageSize);
  const pageIndex = Math.max(0, Math.min(page, pages - 1));
  const first = pageIndex * pageSize;
  const visibleRows = rows.slice(first, first + pageSize);
  const titleOf = (collection, key) => byId[collection].get(key) || textOf(key) || '—';

  function update(row, field, value) {
    onChange(JSON.stringify({ ...data, [group]: data[group].map((item) => item === row ? { ...item, [field]: value } : item) }, null, 2));
  }
  function countInput(row, field, name, minimum = 0) {
    return <input type="number" aria-label={name} value={textOf(row[field])} min={minimum} step="1" disabled={disabled}
      onChange={(event) => update(row, field, event.target.value === '' ? null : Number(event.target.value))} />;
  }
  const headers = {
    requirements: ['Clasă', 'Disciplină', 'Profesor', 'Lecții / săpt.'], time_slots: ['Interval', 'Început', 'Sfârșit'],
    classes: ['Clasă', 'Elevi'], teachers: ['Profesor', 'Discipline'], rooms: ['Sală', 'Locuri', 'Dotări'], subjects: ['Disciplină'],
  };
  return <div className="wf-review">
    <div className="wf-review-bar">
      <label htmlFor={id + '-group'} className="wf-sr">Grup de date</label>
      <select id={id + '-group'} value={group} onChange={(event) => { setGroup(event.target.value); setEditing(false); setPage(0); }}>
        {Object.entries(groups).map(([key, [title]]) => <option value={key} key={key}>{title} ({tables[key].length})</option>)}
      </select>
      {times && days.length > 1 && <select aria-label="Ziua intervalelor" value={day} onChange={(event) => { setSelectedDay(event.target.value); setPage(0); }}>
        {days.map((value) => <option key={value} value={value}>{DAY_NAMES[value]}</option>)}
      </select>}
      {group !== 'constraints' && rows.length > 0 && <Button icon={editing ? Check : Pencil} disabled={disabled} aria-pressed={editing} onClick={() => setEditing(!editing)}>
        {editing ? 'Încheie editarea' : times ? 'Editează orele' : 'Editează'}
      </Button>}
    </div>
    {group === 'constraints' ? <ConstraintEditor data={data} disabled={disabled}
      onChange={(constraints) => onChange(JSON.stringify({ ...data, constraints }, null, 2))} />
      : rows.length > 0 ? <div className="wf-table-wrap" role="region" aria-label={groups[group][0]} tabIndex={0}>
      <table className="wf-table">
        <thead><tr>{headers[group].map((header) => <th scope="col" key={header}>{header}</th>)}</tr></thead>
        <tbody>{visibleRows.map((row, index) => {
          const key = textOf(row[groups[group][1]]) || String(index);
          const title = textOf(row.name) || key;
          if (times) {
            const rowLabel = (DAY_NAMES[row.day] || textOf(row.day)) + ' · ora ' + textOf(row.period);
            return <tr key={key}><th scope="row">{rowLabel}</th>{['start_time', 'end_time'].map((field) => <td key={field}>
              {editing ? <input type="time" aria-label={(field === 'start_time' ? 'Început' : 'Sfârșit') + ' · ' + rowLabel}
                value={textOf(row[field])} onChange={(event) => update(row, field, event.target.value || null)} disabled={disabled} />
                : textOf(row[field]) || <span className="wf-muted">Nespecificat</span>}
            </td>)}</tr>;
          }
          if (group === 'requirements') {
            const label = titleOf('classes', row.class_id) + ' · ' + titleOf('subjects', row.subject_id);
            return <tr key={key}>{['classes', 'subjects', 'teachers'].map((name) => {
              const field = groups[name][1];
              return <td key={name}>{editing ? <select aria-label={headers[group][['classes', 'subjects', 'teachers'].indexOf(name)] + ' · ' + label}
                value={textOf(row[field])} disabled={disabled} onChange={(event) => update(row, field, event.target.value)}>
                {!byId[name].has(row[field]) && <option value={textOf(row[field])}>{textOf(row[field]) || 'Alege'}</option>}
                {tables[name].map((item) => <option key={textOf(item[field])} value={textOf(item[field])}>{textOf(item.name) || textOf(item[field])}</option>)}
              </select> : titleOf(name, row[field])}</td>;
            })}<td>{editing ? countInput(row, 'sessions_per_week', 'Lecții pe săptămână · ' + label, 1) : number(row.sessions_per_week)}</td></tr>;
          }
          return <tr key={key}><th scope="row">{editing ? <input aria-label={'Denumire · ' + title} value={textOf(row.name)}
            onChange={(event) => update(row, 'name', event.target.value)} disabled={disabled} /> : title}</th>
            {group === 'classes' && <td>{editing ? countInput(row, 'student_count', 'Număr de elevi · ' + title) : number(row.student_count)}</td>}
            {group === 'rooms' && <><td>{editing ? countInput(row, 'capacity', 'Capacitate · ' + title) : number(row.capacity)}</td>
              <td>{Array.isArray(row.features) && row.features.map(textOf).join(', ') || '—'}</td></>}
            {group === 'teachers' && <td>{Array.isArray(row.subject_ids) && row.subject_ids.map((item) => titleOf('subjects', item)).join(', ') || '—'}</td>}
          </tr>;
        })}</tbody>
      </table>
    </div> : <p className="wf-empty">Nicio înregistrare în această categorie. Poți adăuga date în editorul JSON.</p>}
    {group !== 'constraints' && pages > 1 && <div className="wf-pagination" role="group" aria-label="Paginarea înregistrărilor">
      <span aria-live="polite">{first + 1}–{first + visibleRows.length} din {rows.length}</span>
      <Button disabled={!pageIndex} onClick={() => setPage(pageIndex - 1)}>Înapoi</Button>
      <Button disabled={pageIndex >= pages - 1} onClick={() => setPage(pageIndex + 1)}>Înainte</Button>
    </div>}
  </div>;
}

function DraftReview({ workspace, draftText, dirty, busy, onDraftChange, onSave }) {
  const id = useId();
  const data = useMemo(() => {
    try {
      const draft = JSON.parse(draftText);
      return draft && typeof draft === 'object' && !Array.isArray(draft) ? draft : null;
    } catch { return null; }
  }, [draftText]);
  return <section className="wf-card">
    <div className="wf-section-title"><div className="wf-title"><BookOpen size={20} aria-hidden="true" /><h2>Date extrase</h2></div>
      {dirty && <span className="wf-dirty">Modificări nesalvate</span>}</div>
    <ExtractionNotes workspace={workspace} />
    {data && <ReviewGrid data={data} disabled={busy} onChange={onDraftChange} />}
    {!data && <p role="alert" className="wf-alert">Corectează structura în editorul JSON pentru a afișa datele.</p>}
    <details className="wf-disclosure wf-json">
      <summary><span><Code2 size={16} aria-hidden="true" /> Editor JSON</span><ChevronDown size={16} /></summary>
      <label className="wf-sr" htmlFor={id}>Datele orarului în format JSON</label>
      <textarea id={id} className="wf-code" spellCheck={false} rows={10} value={draftText} onChange={(event) => onDraftChange(event.target.value)} disabled={busy} />
    </details>
    {(dirty || (workspace.failure && !workspace.snapshot)) && <div className="wf-actions">
      <Button primary icon={Save} onClick={onSave} disabled={busy || !data}>Salvează modificările</Button>
    </div>}
  </section>;
}

export default function WorkflowPanel({
  runtime, catalog, session, workspace, selectedModel, onSelectModel, prompt, onPromptChange,
  draftText, onDraftChange, dirty, busy, retry, quotaRemaining, lastAttempt, runtimeWarning,
  onCreate, onExtract, onSave, onConfirm, onSolve, onVerify, onRefresh, onReload, onShowCalendar,
}) {
  const id = useId();
  const model = catalog.find((item) => item.model_id === selectedModel);
  const failure = workspace?.failure;
  const failedSolve = workspace?.status === 'FAILED' && workspace.snapshot;
  const solved = Boolean(workspace?.solution);
  const hasDraft = Boolean(workspace?.draft);
  const pendingModels = catalog.filter((item) => !session?.models?.[item.model_id]?.draft);
  const selectedNeedsExtraction = !hasDraft || (workspace.status === 'FAILED' && !workspace.snapshot && lastAttempt?.operation === 'extract');
  return <div className="wf" aria-busy={busy}>
    <Progress workspace={workspace} session={session} />
    {!session ? <PromptEditor {...{ prompt, runtime, catalog, busy, onPromptChange, onCreate, onReload }} /> : <>
      <section className="wf-card">
        <div className="wf-section-title"><div className="wf-title"><Layers3 size={20} aria-hidden="true" /><h2>Spațiul modelului</h2></div>
          <Button icon={RefreshCw} disabled={busy} onClick={onRefresh}>Actualizează</Button>
        </div>
        <label htmlFor={id + '-model'} className="wf-label">Model selectat</label>
        <div className="wf-model">
          <select id={id + '-model'} value={selectedModel} disabled={busy || !catalog.length} onChange={(event) => onSelectModel(event.target.value)}>
            {catalog.map((item) => <option key={item.model_id} value={item.model_id}>{item.label || item.model_id}</option>)}
          </select>
          <span className={'wf-state' + (failure ? ' wf-state-failed' : '')}>{statuses[workspace?.status] || statuses.PENDING}</span>
        </div>
        {failure && <div role="alert" className="wf-alert wf-notes"><CircleAlert size={18} aria-hidden="true" /><div>
          <strong>{failureMessages[failure.code] || failure.message}</strong>
          <small>{failure.code}{retry?.reusesResult && ' · Poți relua rezultatul deja generat.'}</small>
        </div></div>}
        <div className="wf-actions">
          {selectedNeedsExtraction && <Button primary icon={ScanText} disabled={busy || !selectedModel || quotaRemaining > 0 || dirty} onClick={() => onExtract([selectedModel])}>Extrage cerințele</Button>}
          {pendingModels.length > 0 && catalog.length > 1 && <Button icon={Layers3} disabled={busy} onClick={() => onExtract(pendingModels.map((item) => item.model_id))}>Extrage pentru toate</Button>}
          {hasDraft && !workspace.snapshot && <Button primary icon={CheckCheck} disabled={busy || dirty} onClick={onConfirm}>Confirmă cerințele</Button>}
          {failedSolve ? <Button primary icon={RefreshCw} disabled={busy || (!retry?.reusesResult && dirty) || !retry?.eligible} onClick={onSolve}>
            {retry?.reusesResult ? 'Reia rezultatul' : 'Reîncearcă generarea'}{retry?.remainingSeconds > 0 && ' (' + retry.remainingSeconds + ' s)'}
          </Button> : workspace?.snapshot && !solved && <Button primary icon={Sparkles} disabled={busy || dirty || quotaRemaining > 0 || workspace.status !== 'CONFIRMED'} onClick={onSolve}>Generează orarul</Button>}
          {solved && !workspace.verification && <Button primary icon={ShieldCheck} disabled={busy || retry?.reusesResult} onClick={onVerify}>Verifică orarul</Button>}
          {solved && <Button primary={Boolean(workspace.verification)} icon={CalendarDays} disabled={busy} onClick={onShowCalendar}>Vezi orarul</Button>}
        </div>
        <ModelUsage model={model} lastAttempt={lastAttempt} runtimeWarning={runtimeWarning} cooldown={quotaRemaining} />
      </section>
      {hasDraft && <DraftReview key={session.session_id + '/' + selectedModel} {...{ workspace, draftText, dirty, busy, onDraftChange, onSave }} />}
      <details className="wf-card wf-disclosure wf-source"><summary><span><FileText size={17} aria-hidden="true" /> Enunțul inițial</span><ChevronDown size={16} /></summary>
        <p>{session.problem?.prompt}</p>
      </details>
    </>}
  </div>;
}
