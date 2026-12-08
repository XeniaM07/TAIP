import { useId, useMemo, useRef, useState } from 'react';
import { ChevronDown, LockKeyhole, Plus, Sparkles, Trash2 } from 'lucide-react';
import { RULE_TYPES, TARGETS } from './constraint-types.js';
import { DAY_NAMES, slotTime } from './timetable.js';
import './insights.css';

const str = (v) => typeof v === 'string' ? v : '';
const rows = (items) => Array.isArray(items) ? items.filter((r) => r && typeof r === 'object') : [];
const strings = (items) => Array.isArray(items) ? items.filter((value) => typeof value === 'string') : [];
const MAX_WEIGHT = 1_000_000;
const MAX_PERIODS = 10_000;
const positiveInt = (value, max) => Number.isInteger(value) && value >= 1 && value <= max;
const validWeight = (weight) => weight === undefined || positiveInt(weight, MAX_WEIGHT);

function choicesFor(data) {
  const choices = {};
  for (const [group, { key }] of Object.entries({ ...TARGETS, subjects: { key: 'subject_id' } })) {
    choices[group] = rows(data[group]).filter((item) => str(item[key])).map((item) => ({
      id: item[key], label: str(item.name) || item[key],
    }));
  }
  const names = Object.fromEntries(['subjects', 'classes', 'teachers'].map((group) => [
    group, new Map(choices[group].map((item) => [item.id, item.label])),
  ]));
  choices.requirements = rows(data.requirements).filter((item) => str(item.requirement_id)).map((item) => ({
    id: item.requirement_id,
    label: [names.classes.get(item.class_id) || str(item.class_id), names.subjects.get(item.subject_id) || str(item.subject_id),
      names.teachers.get(item.teacher_id) || str(item.teacher_id)].filter(Boolean).join(' · ') || item.requirement_id,
  }));
  choices.slots = rows(data.time_slots).filter((item) => str(item.slot_id)).map((item) => ({
    id: item.slot_id, label: [DAY_NAMES[item.day] || str(item.day), slotTime(item).label].filter(Boolean).join(' · '),
  }));
  choices.features = [...new Set(rows(data.rooms).flatMap((room) => strings(room.features)).filter((v) => v.trim()))];
  return choices;
}

function canCreate(spec, choices) {
  return choices[spec.target].length > 0 && (spec.field !== 'slots' || choices.slots.length > 0);
}

function parametersFor(spec, choices, previous = {}) {
  const key = TARGETS[spec.target].key;
  const possibleTargets = choices[spec.target];
  const target = possibleTargets.some((item) => item.id === previous[key]) ? previous[key] : null;
  const parameters = { [key]: target || (spec.all ? null : possibleTargets[0]?.id || '') };
  if (spec.field === 'slots') parameters.slot_ids = Array.isArray(previous.slot_ids) ? previous.slot_ids : [];
  if (spec.field === 'maximum') parameters.maximum = previous.maximum ?? 1;
  if (spec.field === 'feature') parameters.feature = str(previous.feature);
  return parameters;
}

function validationHint(rule, spec, choices) {
  const p = rule.parameters;
  const id = p[TARGETS[spec.target].key];
  if (!(spec.all && id == null) && !choices[spec.target].some((item) => item.id === id)) return 'Alege o înregistrare din schiță.';
  if (spec.field === 'slots' && !strings(p.slot_ids).length) return 'Selectează cel puțin un interval.';
  if (spec.field === 'feature' && !str(p.feature).trim()) return 'Introdu dotarea de care are nevoie lecția.';
  if (spec.field === 'maximum' && !positiveInt(p.maximum, MAX_PERIODS)) return 'Introdu un număr de ore între 1 și 10.000.';
  if (!validWeight(rule.weight)) return 'Introdu o pondere între 1 și 1.000.000.';
  return '';
}

function newId(rules) {
  const prefix = 'rule-' + (globalThis.crypto?.randomUUID?.() || Date.now().toString(36));
  const used = new Set(rules.map((item) => item?.constraint_id));
  let id = prefix;
  for (let suffix = 1; used.has(id); suffix++) id = prefix + '-' + suffix;
  return id;
}

function RuleFields({ rule, choices, onChange, isNew, disabled }) {
  const spec = RULE_TYPES[rule.type];
  const target = TARGETS[spec.target];
  const id = useId();
  const p = rule.parameters;
  const options = choices[spec.target];
  const currentTarget = str(p[target.key]);
  function updateParam(key, value) { onChange({ ...rule, parameters: { ...p, [key]: value } }); }
  function changeType(type) {
    const next = RULE_TYPES[type];
    onChange({ ...rule, type, parameters: parametersFor(next, choices, p),
      severity: isNew ? (next.soft ? 'soft' : 'hard') : rule.severity });
  }
  const slotIds = strings(p.slot_ids);
  const knownSlots = new Set(choices.slots.map((item) => item.id));
  const slots = [...choices.slots, ...slotIds.filter((v) => !knownSlots.has(v)).map((v) => ({ id: v, label: v + ' · lipsă din schiță' }))];
  return <fieldset className="ce-fields" disabled={disabled}>
    <legend className="wf-sr">Parametrii regulii</legend>
    <label>Tip de regulă
      <select autoFocus={isNew} value={rule.type} onChange={(e) => changeType(e.target.value)}>
        {Object.entries(RULE_TYPES).map(([type, value]) => <option key={type} value={type} disabled={type !== rule.type && !canCreate(value, choices)}>{value.title}</option>)}
      </select>
    </label>
    <label>{target.label}
      <select value={currentTarget} onChange={(e) => updateParam(target.key, e.target.value || null)}>
        {spec.all && <option value="">{target.all}</option>}
        {!spec.all && !currentTarget && <option value="">Alege…</option>}
        {currentTarget && !options.some((o) => o.id === currentTarget) && <option value={currentTarget}>{currentTarget} · lipsă din schiță</option>}
        {options.map((item) => <option key={item.id} value={item.id}>{item.label}</option>)}
      </select>
    </label>
    {spec.field === 'slots' && <fieldset className="ce-slots"><legend>Intervale</legend>
      <div>{slots.map((item) => <label key={item.id}><input type="checkbox" checked={slotIds.includes(item.id)}
        onChange={(e) => updateParam('slot_ids', e.target.checked ? [...slotIds, item.id] : slotIds.filter((v) => v !== item.id))} />{item.label}</label>)}</div>
    </fieldset>}
    {spec.field === 'feature' && <label>Dotarea necesară
      <input list={id + '-features'} value={str(p.feature)} onChange={(e) => updateParam('feature', e.target.value)} />
      <datalist id={id + '-features'}>{choices.features.map((feature) => <option key={feature} value={feature} />)}</datalist>
    </label>}
    {spec.field === 'maximum' && <label>Maximum de ore pe zi
      <input type="number" min="1" max={MAX_PERIODS} step="1" value={typeof p.maximum === 'number' ? p.maximum : ''}
        onChange={(e) => updateParam('maximum', e.target.value === '' ? null : Number(e.target.value))} />
    </label>}
    <label>Prioritate<select value={rule.severity} onChange={(e) => onChange({ ...rule, severity: e.target.value })}>
      <option value="hard">Obligatorie</option><option value="soft">Preferință</option>
    </select></label>
    {(rule.severity === 'soft' || !validWeight(rule.weight)) && <label>Pondere
      <input type="number" min="1" max={MAX_WEIGHT} step="1" value={rule.weight === undefined ? 1 : (typeof rule.weight === 'number' ? rule.weight : '')}
        onChange={(e) => onChange({ ...rule, weight: e.target.value === '' ? null : Number(e.target.value) })} />
    </label>}
  </fieldset>;
}

function Priority({ value }) {
  const hard = value === 'hard';
  const Icon = hard ? LockKeyhole : Sparkles;
  return <span className={'ins-pill ins-' + (hard ? 'hard' : 'soft')}><Icon size={13} aria-hidden="true" />{hard ? 'Obligatorie' : 'Preferință'}</span>;
}

export default function ConstraintEditor({ data, onChange, disabled }) {
  const choices = useMemo(() => choicesFor(data), [data]);
  const [adding, setAdding] = useState(null);
  const [expanded, setExpanded] = useState(null);
  const id = useId();
  const addButton = useRef(null);
  if (data.constraints !== undefined && !Array.isArray(data.constraints)) {
    return <p className="wf-empty">Corectează lista de reguli în editorul JSON.</p>;
  }
  const rules = data.constraints || [];
  const firstType = Object.keys(RULE_TYPES).find((type) => canCreate(RULE_TYPES[type], choices));
  const addHint = adding && validationHint(adding, RULE_TYPES[adding.type], choices);
  function endAdd() { setAdding(null); requestAnimationFrame(() => addButton.current?.focus()); }
  function startAdd() {
    const spec = RULE_TYPES[firstType];
    setExpanded(null);
    setAdding({ type: firstType, severity: spec.soft ? 'soft' : 'hard', weight: 1, parameters: parametersFor(spec, choices) });
  }
  function remove(index) {
    onChange(rules.filter((_, n) => n !== index));
    setExpanded(null);
    requestAnimationFrame(() => addButton.current?.focus());
  }
  return <div className="ce">
    {rules.length > 0 && <ul className="ce-list">{rules.map((rule, index) => {
      const type = str(rule?.type);
      const spec = Object.hasOwn(RULE_TYPES, type) ? RULE_TYPES[type] : null;
      const editable = spec && rule.parameters && typeof rule.parameters === 'object' && !Array.isArray(rule.parameters)
        && ['hard', 'soft'].includes(rule.severity);
      const target = spec && TARGETS[spec.target];
      const targetId = target && str(rule?.parameters?.[target.key]);
      const subtitle = target && (choices[spec.target].find((item) => item.id === targetId)?.label || targetId || (spec.all ? target.all : ''));
      const open = expanded === index;
      const hint = editable && open ? validationHint(rule, spec, choices) : '';
      return <li key={str(rule?.constraint_id) + '-' + index} className={'ce-row ' + (rule?.severity === 'hard' ? 'ins-edge-hard' : 'ins-edge-soft')}>
        <button type="button" className="ce-toggle" aria-expanded={open} aria-controls={id + '-rule-' + index}
          onClick={() => setExpanded(open ? null : index)}>
          <span><strong>{spec?.title || type || 'Regulă importată'}</strong>{subtitle && <small>{subtitle}</small>}</span>
          {['hard', 'soft'].includes(rule?.severity) && <Priority value={rule.severity} />}
          <ChevronDown size={16} aria-hidden="true" />
        </button>
        <div id={id + '-rule-' + index} hidden={!open}>{open && <div className="ce-body">
          {editable ? <RuleFields rule={rule} choices={choices} disabled={disabled}
            onChange={(next) => onChange(rules.map((item, n) => n === index ? next : item))} />
            : <p className="wf-empty">Poți modifica această regulă în editorul JSON.</p>}
          {hint && <p className="ce-hint">{hint}</p>}
          <button type="button" className="wf-button ce-remove" disabled={disabled} onClick={() => remove(index)}>
            <Trash2 size={15} aria-hidden="true" />Elimină regula
          </button>
        </div>}</div>
      </li>;
    })}</ul>}
    {!rules.length && <p className="wf-empty">Schița nu conține reguli suplimentare.</p>}
    {adding ? <div className="ce-add">
      <h3>Regulă nouă</h3>
      <RuleFields rule={adding} choices={choices} onChange={setAdding} isNew disabled={disabled} />
      {addHint && <p className="ce-hint" id={id + '-hint'}>{addHint}</p>}
      <div className="wf-actions">
        <button className="wf-button wf-button-primary" type="button" disabled={disabled || Boolean(addHint)} aria-describedby={addHint ? id + '-hint' : undefined}
          onClick={() => { onChange([...rules, { ...adding, constraint_id: newId(rules), source_text: null }]); endAdd(); }}>
          <Plus size={16} aria-hidden="true" />Adaugă în schiță
        </button>
        <button type="button" className="wf-button" disabled={disabled} onClick={endAdd}>Renunță</button>
      </div>
    </div> : firstType ? <button type="button" ref={addButton} className="wf-button" onClick={startAdd} disabled={disabled}>
      <Plus size={16} aria-hidden="true" />Adaugă regulă
    </button> : <p className="ce-hint">Completează mai întâi clasele, profesorii, sălile sau lecțiile în schiță. Pentru indisponibilități ai nevoie și de intervale.</p>}
  </div>;
}
