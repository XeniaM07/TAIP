import { useId, useMemo, useState } from 'react';
import { ArrowRight, BookOpen, CalendarDays, Check, CheckCheck, ChevronDown, CircleAlert, Clock3, Code2, FileText, Layers3, LoaderCircle, Pencil, RefreshCw, Save, ScanText, ShieldCheck, Sparkles } from 'lucide-react';
import { DAY_NAMES } from './timetable.js';
import ConstraintEditor from './ConstraintEditor.jsx';
import './workflow-panel.css';

const numberFormat = new Intl.NumberFormat('en-US', { maximumFractionDigits: 3 });
const number = (value) => Number.isFinite(value) ? numberFormat.format(value) : '—';
const statuses = {
  PENDING: 'Pending', DRAFT: 'Ready for review', CONFIRMED: 'Confirmed',
  EXTRACTING: 'Extracting', SOLVING: 'Generating', COMPLETED: 'Generated', FAILED: 'Needs attention',
};
const stages = ['Describe', 'Review', 'Generate', 'Verify'];
const groups = {
  requirements: ['Lessons', 'requirement_id'], constraints: ['Rules', 'constraint_id'], time_slots: ['Time slots', 'slot_id'],
  classes: ['Classes', 'class_id'], teachers: ['Teachers', 'teacher_id'],
  rooms: ['Rooms', 'room_id'], subjects: ['Subjects', 'subject_id'],
};
const failureMessages = {
  timeout: 'The model timed out.',
  network_error: 'The connection to the provider was interrupted.',
  rate_limit: 'The provider’s request limit was reached.',
  local_rate_limit: 'This model has reached its request budget.',
  admission_unavailable: 'Quota information is temporarily unavailable.',
  provider_unavailable: 'The provider is temporarily unavailable.',
  coordinator_busy: 'Other requests are in progress.',
  configuration_error: 'Check the provider configuration.',
  auth_error: 'The provider rejected the credentials.',
  permission_denied: 'This account cannot access the selected model.',
  model_unavailable: 'The configured model is unavailable.',
  quota_exceeded: 'The provider account has reached its quota.',
  request_budget_exceeded: 'The request exceeds the token budget.',
  invalid_json: 'The model returned invalid JSON.',
  invalid_schema: 'The model’s response does not match the timetable format.',
  invalid_envelope: 'The provider returned an unexpected response format.',
  incomplete_response: 'The model returned an incomplete response.',
  output_truncated: 'The model’s response exceeded the length limit.',
  provider_refusal: 'The provider declined the request.',
  provider_error: 'The provider reported an error.',
  http_error: 'The provider rejected the request.',
  unsupported_encoding: 'This response encoding is unsupported.',
  response_too_large: 'The response exceeded the size limit.',
  input_too_large: 'The input exceeded the size limit.',
  resource_limit: 'The timetable exceeds the processing limits.',
  model_mismatch: 'The response belongs to a different model or version.',
  invalid_request: 'The model received invalid input.',
  invalid_response: 'The model returned an unexpected result for this operation.',
  unexpected_error: 'The operation could not be completed.',
};
const quotaWarnings = {
  'Configured minute request budget is near its limit.': 'The per-minute request limit is almost reached.',
  'Configured daily request budget is near its limit.': 'The daily request limit is almost reached.',
  'Configured minute token budget is near its limit.': 'The per-minute token limit is almost reached.',
  'Configured concurrent request budget is near its limit.': 'Nearly all concurrent request slots are in use.',
};

function Button({ icon: Icon, children, primary = false, ...props }) {
  return <button type="button" className={'wf-button' + (primary ? ' wf-button-primary' : '')} {...props}>
    {Icon && <Icon aria-hidden="true" size={16} />}<span>{children}</span>
  </button>;
}

export function ExtractionStatus({ modelIds, catalog }) {
  const count = modelIds?.length || 0;
  const firstModel = count === 1 && catalog.find(model => model.model_id === modelIds[0]);
  const target = count === 1 ? firstModel?.label || modelIds[0] : count + ' models';
  return <div className="wf-extraction-status" role="status" aria-atomic="true">
    {count > 0 && <div className="wf-extraction-indicator">
      <ScanText size={18} aria-hidden="true" />
      <span>Extracting requirements with {target}…</span>
      <span className="wf-extraction-track" aria-hidden="true" />
    </div>}
  </div>;
}

function Progress({ workspace, session }) {
  let current = 0;
  if (session) current = 1;
  if (workspace?.snapshot) current = 2;
  if (workspace?.solution) current = 3;
  const complete = Boolean(workspace?.verification);
  return <ol className="wf-progress" aria-label="Timetable workflow">
    {stages.map((label, index) => {
      const done = index < current || complete;
      return <li key={label} data-state={done ? 'done' : index === current ? 'current' : 'next'} aria-current={!done && index === current ? 'step' : undefined}>
        <span className="wf-step-dot" aria-hidden="true">{done ? <Check size={13} strokeWidth={2.8} /> : index + 1}</span>
        <span>{label}{done && <span className="wf-sr">, complete</span>}</span>
      </li>;
    })}
  </ol>;
}

function PromptEditor({ prompt, runtime, catalog, busy, onPromptChange, onCreate, onReload }) {
  const id = useId();
  const bytes = useMemo(() => new TextEncoder().encode(prompt).length, [prompt]);
  const tooLarge = bytes > 16384;
  return <section className="wf-card wf-composer">
    <div className="wf-title"><span className="wf-symbol"><FileText size={22} aria-hidden="true" /></span><h2><label htmlFor={id}>Describe your timetable</label></h2></div>
    <p className="wf-helper" id={id + '-hint'}>Include classes, teachers, rooms and available time slots.</p>
    <textarea id={id} className="wf-prompt" value={prompt} onChange={(event) => onPromptChange(event.target.value)} disabled={busy}
      maxLength={20000} aria-invalid={tooLarge} aria-describedby={id + (tooLarge ? '-limit' : '-hint')} rows={6}
      placeholder="Class 9A has 28 students and needs two math lessons a week…" />
    {tooLarge && <p className="wf-alert" id={id + '-limit'}>Shorten the description to fit the 16,384-byte limit.</p>}
    <div className="wf-actions">
      <Button primary icon={busy ? LoaderCircle : ArrowRight} disabled={busy || tooLarge || !prompt.trim() || !runtime || !catalog.length} onClick={onCreate}>Create session</Button>
      {runtime?.mode === 'mock' && runtime.demo_prompt && prompt !== runtime.demo_prompt &&
        <Button icon={FileText} disabled={busy} onClick={() => onPromptChange(runtime.demo_prompt)}>Use demo prompt</Button>}
      {!runtime && <Button icon={RefreshCw} disabled={busy} onClick={onReload}>Reload models</Button>}
    </div>
    {runtime?.mode === 'mock' && <p className="wf-footnote">In demo mode, automatic extraction uses the demo prompt.</p>}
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
    facts.push(['Requests per minute', number(quota.requests_in_minute) + ' / ' + number(limits?.requests_per_minute)],
      ['Requests per day', number(quota.requests_in_day) + ' / ' + number(limits?.requests_per_day)],
      ['Tokens per minute', number(quota.tokens_in_minute) + ' / ' + number(limits?.tokens_per_minute)],
      ['Active requests', number(quota.in_flight)]);
  }
  if (lastAttempt) {
    facts.push(['Last operation', lastAttempt.operation === 'extract' ? 'Extraction' : 'Generation'],
      ['Model', invocation?.returned_model_id || invocation?.requested_model_id || lastAttempt.model_id],
      ['Duration', number(lastAttempt.duration_ms) + ' ms']);
  }
  if (usage) {
    facts.push(['Input / output tokens', number(usage.input_tokens) + ' / ' + number(usage.output_tokens)], ['Total tokens', number(usage.total_tokens)]);
    if (Number.isFinite(usage.cost_usd)) facts.push(['Reported cost', String(usage.cost_usd) + ' USD']);
  }
  return <div className="wf-usage">
    {cooldown > 0 && <p className="wf-alert"><Clock3 size={16} /> This model is on cooldown for {cooldown} s.</p>}
    {runtimeWarning && <p className="wf-alert">{runtimeWarning}</p>}
    {warnings.map((warning) => <p className="wf-alert" key={warning}>{quotaWarnings[warning] || warning}</p>)}
    {facts.length > 0 && <details className="wf-disclosure">
      <summary><span>Model activity</span><ChevronDown size={16} /></summary>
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
    <div>{missing.length > 0 && <><strong>Missing information</strong><ul>{missing.map((item, index) =>
      <li key={index}>{item.code === 'MOCK_FIXTURE_ONLY' ? 'Enter the data in the JSON editor or start a new session with the demo prompt.' : item.message}</li>)}</ul></>}
    {unsupported.length > 0 && <><strong>Unsupported requirements</strong><ul>{unsupported.map((text, index) => <li key={index}>{text}</li>)}</ul></>}</div>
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
    requirements: ['Class', 'Subject', 'Teacher', 'Lessons per week'], time_slots: ['Time slot', 'Start', 'End'],
    classes: ['Class', 'Students'], teachers: ['Teacher', 'Subjects'], rooms: ['Room', 'Seats', 'Features'], subjects: ['Subject'],
  };
  return <div className="wf-review">
    <div className="wf-review-bar">
      <label htmlFor={id + '-group'} className="wf-sr">Data category</label>
      <select id={id + '-group'} value={group} onChange={(event) => { setGroup(event.target.value); setEditing(false); setPage(0); }}>
        {Object.entries(groups).map(([key, [title]]) => <option value={key} key={key}>{title} ({tables[key].length})</option>)}
      </select>
      {times && days.length > 1 && <select aria-label="Day of week" value={day} onChange={(event) => { setSelectedDay(event.target.value); setPage(0); }}>
        {days.map((value) => <option key={value} value={value}>{DAY_NAMES[value]}</option>)}
      </select>}
      {group !== 'constraints' && rows.length > 0 && <Button icon={editing ? Check : Pencil} disabled={disabled} aria-pressed={editing} onClick={() => setEditing(!editing)}>
        {editing ? 'Done editing' : times ? 'Edit times' : 'Edit'}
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
            const rowLabel = (DAY_NAMES[row.day] || textOf(row.day)) + ' · period ' + textOf(row.period);
            return <tr key={key}><th scope="row">{rowLabel}</th>{['start_time', 'end_time'].map((field) => <td key={field}>
              {editing ? <input type="time" aria-label={(field === 'start_time' ? 'Start' : 'End') + ' · ' + rowLabel}
                value={textOf(row[field])} onChange={(event) => update(row, field, event.target.value || null)} disabled={disabled} />
                : textOf(row[field]) || <span className="wf-muted">Unspecified</span>}
            </td>)}</tr>;
          }
          if (group === 'requirements') {
            const label = titleOf('classes', row.class_id) + ' · ' + titleOf('subjects', row.subject_id);
            return <tr key={key}>{['classes', 'subjects', 'teachers'].map((name) => {
              const field = groups[name][1];
              return <td key={name}>{editing ? <select aria-label={headers[group][['classes', 'subjects', 'teachers'].indexOf(name)] + ' · ' + label}
                value={textOf(row[field])} disabled={disabled} onChange={(event) => update(row, field, event.target.value)}>
                {!byId[name].has(row[field]) && <option value={textOf(row[field])}>{textOf(row[field]) || 'Select'}</option>}
                {tables[name].map((item) => <option key={textOf(item[field])} value={textOf(item[field])}>{textOf(item.name) || textOf(item[field])}</option>)}
              </select> : titleOf(name, row[field])}</td>;
            })}<td>{editing ? countInput(row, 'sessions_per_week', 'Lessons per week · ' + label, 1) : number(row.sessions_per_week)}</td></tr>;
          }
          return <tr key={key}><th scope="row">{editing ? <input aria-label={'Name · ' + title} value={textOf(row.name)}
            onChange={(event) => update(row, 'name', event.target.value)} disabled={disabled} /> : title}</th>
            {group === 'classes' && <td>{editing ? countInput(row, 'student_count', 'Student count · ' + title) : number(row.student_count)}</td>}
            {group === 'rooms' && <><td>{editing ? countInput(row, 'capacity', 'Capacity · ' + title) : number(row.capacity)}</td>
              <td>{Array.isArray(row.features) && row.features.map(textOf).join(', ') || '—'}</td></>}
            {group === 'teachers' && <td>{Array.isArray(row.subject_ids) && row.subject_ids.map((item) => titleOf('subjects', item)).join(', ') || '—'}</td>}
          </tr>;
        })}</tbody>
      </table>
    </div> : <p className="wf-empty">No entries in this category. Add data in the JSON editor.</p>}
    {group !== 'constraints' && pages > 1 && <div className="wf-pagination" role="group" aria-label="Table pagination">
      <span aria-live="polite">{first + 1}–{first + visibleRows.length} of {rows.length}</span>
      <Button disabled={!pageIndex} onClick={() => setPage(pageIndex - 1)}>Previous</Button>
      <Button disabled={pageIndex >= pages - 1} onClick={() => setPage(pageIndex + 1)}>Next</Button>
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
    <div className="wf-section-title"><div className="wf-title"><BookOpen size={20} aria-hidden="true" /><h2>Extracted data</h2></div>
      {dirty && <span className="wf-dirty">Unsaved changes</span>}</div>
    <ExtractionNotes workspace={workspace} />
    {data && <ReviewGrid data={data} disabled={busy} onChange={onDraftChange} />}
    {!data && <p role="alert" className="wf-alert">Fix the JSON structure to preview this draft.</p>}
    <details className="wf-disclosure wf-json">
      <summary><span><Code2 size={16} aria-hidden="true" /> JSON editor</span><ChevronDown size={16} /></summary>
      <label className="wf-sr" htmlFor={id}>Timetable data in JSON</label>
      <textarea id={id} className="wf-code" spellCheck={false} rows={10} value={draftText} onChange={(event) => onDraftChange(event.target.value)} disabled={busy} />
    </details>
    {(dirty || (workspace.failure && !workspace.snapshot)) && <div className="wf-actions">
      <Button primary icon={Save} onClick={onSave} disabled={busy || !data}>Save changes</Button>
    </div>}
  </section>;
}

export default function WorkflowPanel({
  runtime, catalog, session, workspace, selectedModel, onSelectModel, prompt, onPromptChange,
  draftText, onDraftChange, dirty, busy, extractingModels, retry, quotaRemaining, lastAttempt, runtimeWarning,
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
  const extractingSelected = extractingModels?.includes(selectedModel);
  return <div className="wf">
    <Progress workspace={workspace} session={session} />
    {!session ? <PromptEditor {...{ prompt, runtime, catalog, busy, onPromptChange, onCreate, onReload }} /> : <>
      <section className="wf-card">
        <div className="wf-section-title"><div className="wf-title"><Layers3 size={20} aria-hidden="true" /><h2>Model workspace</h2></div>
          <Button icon={RefreshCw} disabled={busy} onClick={onRefresh}>Refresh</Button>
        </div>
        <label htmlFor={id + '-model'} className="wf-label">Selected model</label>
        <div className="wf-model">
          <select id={id + '-model'} value={selectedModel} disabled={busy || !catalog.length} onChange={(event) => onSelectModel(event.target.value)}>
            {catalog.map((item) => <option key={item.model_id} value={item.model_id}>{item.label || item.model_id}</option>)}
          </select>
          {!extractingSelected && <span className={'wf-state' + (failure ? ' wf-state-failed' : '')}>{statuses[workspace?.status] || statuses.PENDING}</span>}
        </div>
        {failure && !extractingSelected && <div role="alert" className="wf-alert wf-notes"><CircleAlert size={18} aria-hidden="true" /><div>
          <strong>{failureMessages[failure.code] || failure.message}</strong>
          <small>{failure.code}{retry?.reusesResult && ' · The generated result is ready to resume.'}</small>
        </div></div>}
        <div className="wf-actions" aria-busy={busy}>
          {selectedNeedsExtraction && <Button primary icon={ScanText} disabled={busy || !selectedModel || quotaRemaining > 0 || dirty} onClick={() => onExtract([selectedModel])}>Extract requirements</Button>}
          {pendingModels.length > 0 && catalog.length > 1 && <Button icon={Layers3} disabled={busy} onClick={() => onExtract(pendingModels.map((item) => item.model_id))}>Extract for all models</Button>}
          {hasDraft && !workspace.snapshot && <Button primary icon={CheckCheck} disabled={busy || dirty} onClick={onConfirm}>Confirm requirements</Button>}
          {failedSolve ? <Button primary icon={RefreshCw} disabled={busy || (!retry?.reusesResult && dirty) || !retry?.eligible} onClick={onSolve}>
            {retry?.reusesResult ? 'Resume result' : 'Retry generation'}{retry?.remainingSeconds > 0 && ' (' + retry.remainingSeconds + ' s)'}
          </Button> : workspace?.snapshot && !solved && <Button primary icon={Sparkles} disabled={busy || dirty || quotaRemaining > 0 || workspace.status !== 'CONFIRMED'} onClick={onSolve}>Generate timetable</Button>}
          {solved && !workspace.verification && <Button primary icon={ShieldCheck} disabled={busy || retry?.reusesResult} onClick={onVerify}>Verify timetable</Button>}
          {solved && <Button primary={Boolean(workspace.verification)} icon={CalendarDays} disabled={busy} onClick={onShowCalendar}>View timetable</Button>}
        </div>
        <ExtractionStatus modelIds={extractingModels} catalog={catalog} />
        <ModelUsage model={model} lastAttempt={lastAttempt} runtimeWarning={runtimeWarning} cooldown={quotaRemaining} />
      </section>
      {hasDraft && <DraftReview key={session.session_id + '/' + selectedModel} {...{ workspace, draftText, dirty, busy, onDraftChange, onSave }} />}
      <details className="wf-card wf-disclosure wf-source"><summary><span><FileText size={17} aria-hidden="true" /> Original prompt</span><ChevronDown size={16} /></summary>
        <p>{session.problem?.prompt}</p>
      </details>
    </>}
  </div>;
}
