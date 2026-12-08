export const DAY_NAMES = Object.freeze({
  monday: 'Luni', tuesday: 'Marți', wednesday: 'Miercuri', thursday: 'Joi', friday: 'Vineri',
});

const STORAGE_KEY = 'taip-studio-bell-times-v1';
const clockPattern = /^(?:[01]\d|2[0-3]):[0-5]\d$/;

export function validBellRange(start, end) {
  return clockPattern.test(start) && clockPattern.test(end) && end > start;
}

export function readBellTimes() {
  try {
    const stored = JSON.parse(window.localStorage.getItem(STORAGE_KEY) || '{}');
    return Object.fromEntries(Object.entries(stored).filter(([period, range]) =>
      /^\d+$/.test(period) && validBellRange(range?.start, range?.end)));
  } catch {
    return {};
  }
}

export function persistBellTimes(values) {
  try {
    window.localStorage.setItem(STORAGE_KEY, JSON.stringify(values));
    return true;
  } catch {
    return false;
  }
}

// A display preference may fill an entirely undated period. Explicit partial
// ranges retain their provenance instead of combining two unrelated clocks.
export function slotTime(slot, bellTimes = {}) {
  if (!slot) return { start: '', end: '', label: 'Interval necunoscut', local: false };
  let start = slot.start_time || '';
  let end = slot.end_time || '';
  const fallback = bellTimes[slot.period];
  const local = !start && !end && validBellRange(fallback?.start, fallback?.end);
  if (local) ({ start, end } = fallback);
  let label = `Ora ${slot.period}`;
  if (start && end) label = `${start}–${end}`;
  else if (start) label = `De la ${start}`;
  else if (end) label = `Până la ${end}`;
  return { start, end, label, local };
}

export function subjectTone(subjectId, subjects = []) {
  const index = subjects.findIndex(subject => subject.subject_id === subjectId);
  return index < 0 ? 6 : index % 6;
}

export function assignmentKey(assignment) {
  return JSON.stringify([assignment.requirement_id, assignment.occurrence, assignment.slot_id, assignment.room_id]);
}

const indexBy = (items, key) => new Map((items || []).map(item => [item[key], item]));

export function buildTimetable(data, solution, verification, bellTimes = {}) {
  const slots = indexBy(data?.time_slots, 'slot_id');
  const requirements = indexBy(data?.requirements, 'requirement_id');
  const classes = indexBy(data?.classes, 'class_id');
  const teachers = indexBy(data?.teachers, 'teacher_id');
  const subjects = indexBy(data?.subjects, 'subject_id');
  const rooms = indexBy(data?.rooms, 'room_id');
  const tones = new Map((data?.subjects || []).map((s, index) => [s.subject_id, index % 6]));
  const issuesByAssignment = new Map();
  const currentVerification = verification && verification.solution_id === solution?.solution_id
    && verification.snapshot_id === solution?.snapshot_id ? verification : null;
  for (const violation of currentVerification?.violations || []) {
    const distinct = new Set((violation.lessons || []).map(assignmentKey));
    for (const key of distinct) {
      if (!issuesByAssignment.has(key)) issuesByAssignment.set(key, []);
      issuesByAssignment.get(key).push(violation);
    }
  }

  const daySet = new Set();
  const byPeriod = new Map();
  const unplaced = [];
  for (const slot of slots.values()) {
    if (!Object.hasOwn(DAY_NAMES, slot.day)) continue;
    daySet.add(slot.day);
    if (!byPeriod.has(slot.period)) byPeriod.set(slot.period, { period: slot.period, cells: new Map() });
    const row = byPeriod.get(slot.period);
    const time = slotTime(slot, bellTimes);
    row.cells.set(slot.day, { time, lessons: [] });
  }

  const duplicates = new Map();
  const lessons = (solution?.assignments || []).map(assignment => {
    const logicalKey = assignmentKey(assignment);
    const copy = duplicates.get(logicalKey) || 0;
    duplicates.set(logicalKey, copy + 1);
    const req = requirements.get(assignment.requirement_id);
    const slot = slots.get(assignment.slot_id);
    const lesson = {
      key: `${logicalKey}:${copy}`,
      classId: req?.class_id,
      className: classes.get(req?.class_id)?.name || req?.class_id || 'Clasă necunoscută',
      subject: subjects.get(req?.subject_id)?.name || req?.subject_id || `Cerință ${assignment.requirement_id}`,
      subjectId: req?.subject_id,
      teacher: teachers.get(req?.teacher_id)?.name || req?.teacher_id || 'Profesor necunoscut',
      room: rooms.get(assignment.room_id)?.name || assignment.room_id || 'Sală necunoscută',
      slot,
      slotId: assignment.slot_id,
      time: slotTime(slot, bellTimes),
      tone: tones.get(req?.subject_id) ?? 6,
      issues: issuesByAssignment.get(logicalKey) || [],
    };
    const cell = slot && byPeriod.get(slot.period)?.cells.get(slot.day);
    if (cell) cell.lessons.push(lesson);
    else unplaced.push(lesson);
    return lesson;
  });
  const rows = [...byPeriod.values()].sort((a, b) => a.period - b.period);
  for (const row of rows) {
    const times = [...row.cells.values()].map(cell => cell.time);
    const first = times[0];
    row.sharedTime = times.every(time => time.label === first.label && time.local === first.local) ? first : null;
  }

  return { days: Object.keys(DAY_NAMES).filter(day => daySet.has(day)), rows, lessons, unplaced };
}
