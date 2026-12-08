import assert from 'node:assert/strict';
import test from 'node:test';
import { buildTimetable, slotTime, subjectTone, validBellRange } from '../src/timetable.js';

const data = {
  classes: [{ class_id: 'a', name: '9A' }, { class_id: 'b', name: '9B' }],
  teachers: [{ teacher_id: 'prof', name: 'Ana' }],
  subjects: [{ subject_id: 'math', name: 'Matematică' }, { subject_id: 'it', name: 'Informatică' }],
  rooms: [{ room_id: '101', name: 'Sala 101' }],
  time_slots: [
    { slot_id: 'fri', day: 'friday', period: 1, start_time: '09:00', end_time: '09:50' },
    { slot_id: 'mon', day: 'monday', period: 1, start_time: '08:00', end_time: '08:50' },
    { slot_id: 'mon2', day: 'monday', period: 2 },
  ],
  requirements: [
    { requirement_id: 'ra', class_id: 'a', teacher_id: 'prof', subject_id: 'math' },
    { requirement_id: 'rb', class_id: 'b', teacher_id: 'prof', subject_id: 'it' },
  ],
};
const math = { requirement_id: 'ra', slot_id: 'mon', room_id: '101', occurrence: 0 };
const it = { requirement_id: 'rb', slot_id: 'mon', room_id: '101', occurrence: 0 };

test('weekly grid retains overlapping lessons and individual clock ranges per weekday', () => {
  const result = buildTimetable(data, { assignments: [math, it] });
  assert.deepEqual(result.days, ['monday', 'friday']);
  const row = result.rows[0];
  assert.equal(row.sharedTime, null);
  const monday = row.cells.get('monday');
  assert.equal(monday.time.label, '08:00–08:50');
  assert.equal(row.cells.get('friday').time.label, '09:00–09:50');
  assert.deepEqual(monday.lessons.map(lesson => lesson.subject), ['Matematică', 'Informatică']);
  assert.deepEqual(monday.lessons.map(lesson => lesson.tone), [0, 1]);
  assert.equal(subjectTone('it', data.subjects), 1);
});

test('clock labels preserve incomplete data and distinguish local preferences from official times', () => {
  const bells = { 1: { start: '08:15', end: '09:00' } };
  assert.deepEqual(slotTime(data.time_slots[0], bells), {
    start: '09:00', end: '09:50', label: '09:00–09:50', local: false,
  });
  assert.equal(slotTime({ period: 1 }).label, 'Period 1');
  assert.deepEqual(slotTime({ period: 1 }, bells), {
    start: '08:15', end: '09:00', label: '08:15–09:00', local: true,
  });
  assert.equal(slotTime({ period: 1, start_time: '10:00' }, bells).label, 'From 10:00');
  assert.equal(slotTime({ period: 1, end_time: '10:50' }, bells).label, 'Until 10:50');
  assert.equal(validBellRange('24:00', '25:00'), false);
  assert.equal(validBellRange('10:50', '10:00'), false);
});

test('unmapped times and unresolved requirements remain inspectable', () => {
  const orphan = { ...math, slot_id: 'unlisted', requirement_id: 'unknown-req' };
  const model = buildTimetable(data, { assignments: [math, orphan] });
  assert.equal(model.lessons.length, 2);
  assert.equal(model.unplaced[0].subject, 'Requirement unknown-req');
  assert.equal(model.unplaced[0].time.label, 'Unknown time slot');
});

test('findings link to exact assignments, including duplicate occurrences in different rooms', () => {
  const otherRoom = { ...math, room_id: 'other' };
  const finding = { code: 'room.capacity', severity: 'hard', lessons: [math, math] };
  const result = buildTimetable(data, { assignments: [math, math, otherRoom] }, { violations: [finding] });
  assert.equal(new Set(result.lessons.map(lesson => lesson.key)).size, 3);
  assert.deepEqual(result.lessons.map(lesson => lesson.issues.length), [1, 1, 0]);
});

test('a report from a previous solution or snapshot cannot mark a current lesson', () => {
  const solution = { solution_id: 'current', snapshot_id: 'v2', assignments: [math] };
  const report = { solution_id: 'current', snapshot_id: 'v2', violations: [{ lessons: [math] }] };
  assert.equal(buildTimetable(data, solution, report).lessons[0].issues.length, 1);
  for (const previous of [{ ...report, solution_id: 'old' }, { ...report, snapshot_id: 'v1' }]) {
    assert.equal(buildTimetable(data, solution, previous).lessons[0].issues.length, 0);
  }
});
