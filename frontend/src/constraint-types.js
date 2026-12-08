export const RULE_TYPES = {
  teacher_unavailable: { title: 'Indisponibilitate profesor', target: 'teachers', field: 'slots' },
  room_unavailable: { title: 'Indisponibilitate sală', target: 'rooms', field: 'slots' },
  class_unavailable: { title: 'Indisponibilitate clasă', target: 'classes', field: 'slots' },
  room_feature_required: { title: 'Dotare necesară în sală', target: 'requirements', field: 'feature' },
  max_class_periods_per_day: { title: 'Limită zilnică de ore', target: 'classes', field: 'maximum' },
  teacher_preferred_slots: { title: 'Ore preferate de profesor', target: 'teachers', field: 'slots', soft: true },
  minimize_teacher_gaps: { title: 'Ferestre între orele profesorului', target: 'teachers', all: true, soft: true },
  minimize_class_gaps: { title: 'Ferestre între orele clasei', target: 'classes', all: true, soft: true },
  balance_class_daily_load: { title: 'Încărcare zilnică echilibrată', target: 'classes', all: true, soft: true },
};

export const TARGETS = {
  teachers: { key: 'teacher_id', label: 'Profesor', all: 'Toți profesorii' },
  classes: { key: 'class_id', label: 'Clasă', all: 'Toate clasele' },
  rooms: { key: 'room_id', label: 'Sală' },
  requirements: { key: 'requirement_id', label: 'Lecție' },
};
