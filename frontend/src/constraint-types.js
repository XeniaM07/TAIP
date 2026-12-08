export const RULE_TYPES = {
  teacher_unavailable: { title: 'Teacher unavailable', target: 'teachers', field: 'slots' },
  room_unavailable: { title: 'Room unavailable', target: 'rooms', field: 'slots' },
  class_unavailable: { title: 'Class unavailable', target: 'classes', field: 'slots' },
  room_feature_required: { title: 'Required room feature', target: 'requirements', field: 'feature' },
  max_class_periods_per_day: { title: 'Daily class limit', target: 'classes', field: 'maximum' },
  teacher_preferred_slots: { title: 'Preferred teaching times', target: 'teachers', field: 'slots', soft: true },
  minimize_teacher_gaps: { title: 'Minimize teacher gaps', target: 'teachers', all: true, soft: true },
  minimize_class_gaps: { title: 'Minimize class gaps', target: 'classes', all: true, soft: true },
  balance_class_daily_load: { title: 'Balance daily class workload', target: 'classes', all: true, soft: true },
};

export const TARGETS = {
  teachers: { key: 'teacher_id', label: 'Teacher', all: 'All teachers' },
  classes: { key: 'class_id', label: 'Class', all: 'All classes' },
  rooms: { key: 'room_id', label: 'Room' },
  requirements: { key: 'requirement_id', label: 'Lesson' },
};
