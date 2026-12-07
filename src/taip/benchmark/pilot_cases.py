"""Versioned Romanian prompts with reference data and hand-labelled candidates."""

from dataclasses import dataclass

from taip.common import timetable_contracts as tt


@dataclass(frozen=True)
class PilotCase:
    case_id: str
    prompt: str
    data: tt.TimetableData
    valid_slots: tuple[str, str]
    challenge_slots: tuple[str, str]
    challenge_room: str = "lab"
    expected_status: str = "failed"
    expected_penalty: int | None = None

    def candidate(self, *, challenge: bool) -> tuple[tt.LessonAssignment, ...]:
        slots = self.challenge_slots if challenge else self.valid_slots
        room = self.challenge_room if challenge else "lab"
        return tuple(tt.LessonAssignment("lesson", index, slot, room) for index, slot in enumerate(slots))


PILOT_VERSION = "timetable-pilot-v1"
_BASE_PROMPT = (
    "Clasa 9A are 24 de elevi și două lecții de Informatică pe săptămână cu Ana Ionescu. "
    "Sala L1 are 30 de locuri și calculatoare. Sala S1 are 20 de locuri. Sala S2 are 30 de locuri și nu are calculatoare. "
    "Sunt disponibile luni și marți, orele 1, 2 și 3. Fiecare lecție ocupă o oră."
)
_ORDINARY = ("mon1", "mon2")
_SPLIT = ("mon1", "tue1")
_GAP = ("mon1", "mon3")


def _case(
    case_id: str, quote: str = "", rule_type: tt.ConstraintType | None = None,
    parameters: tt.ConstraintParameters | None = None, *,
    valid: tuple[str, str] = _ORDINARY, challenge: tuple[str, str] = _ORDINARY,
    room: str = "lab", soft: bool = False, penalty: int | None = None,
) -> PilotCase:
    rules = ()
    if rule_type is not None and parameters is not None:
        severity = tt.ConstraintSeverity.SOFT if soft else tt.ConstraintSeverity.HARD
        rules = (tt.TimetableConstraint("rule", rule_type, severity, parameters, source_text=quote),)
    data = tt.TimetableData(
        classes=(tt.SchoolClass("class", "9A", 24),),
        teachers=(tt.Teacher("teacher", "Ana Ionescu", ("subject",)),),
        subjects=(tt.Subject("subject", "Informatică"),),
        rooms=(tt.Room("lab", "L1", 30, ("computers",)), tt.Room("room", "S1", 20), tt.Room("room2", "S2", 30)),
        time_slots=tuple(
            tt.TimeSlot(f"{prefix}{period}", day, period)
            for prefix, day in (("mon", tt.Weekday.MONDAY), ("tue", tt.Weekday.TUESDAY))
            for period in (1, 2, 3)
        ),
        requirements=(tt.TeachingRequirement("lesson", "class", "subject", "teacher", 2),),
        constraints=rules,
    )
    return PilotCase(case_id, f"{_BASE_PROMPT} {quote}".strip(), data, valid, challenge, room,
                     "verified" if soft else "failed", penalty)


PILOT_CASES = (
    _case("capacity", room="room"),
    _case("collision", challenge=("mon1", "mon1")),
    _case("teacher-unavailable", "Ana Ionescu este indisponibilă luni, ora 3.",
          tt.ConstraintType.TEACHER_UNAVAILABLE, tt.TeacherUnavailable("teacher", ("mon3",)), challenge=_GAP),
    _case("room-unavailable", "Sala L1 este indisponibilă luni, ora 3.",
          tt.ConstraintType.ROOM_UNAVAILABLE, tt.RoomUnavailable("lab", ("mon3",)), challenge=_GAP),
    _case("class-unavailable", "Clasa 9A este indisponibilă luni, ora 3.",
          tt.ConstraintType.CLASS_UNAVAILABLE, tt.ClassUnavailable("class", ("mon3",)), challenge=_GAP),
    _case("room-feature", "Toate lecțiile de Informatică se țin într-o sală cu calculatoare.",
          tt.ConstraintType.ROOM_FEATURE_REQUIRED, tt.RoomFeatureRequired("lesson", "computers"), room="room2"),
    _case("daily-limit", "Clasa 9A poate avea cel mult o lecție pe zi.",
          tt.ConstraintType.MAX_CLASS_PERIODS_PER_DAY, tt.MaxClassPeriodsPerDay("class", 1), valid=_SPLIT),
    _case("preferred-slots", "Ana Ionescu preferă luni orele 1 și 2, dar preferința nu este obligatorie.",
          tt.ConstraintType.TEACHER_PREFERRED_SLOTS, tt.TeacherPreferredSlots("teacher", _ORDINARY),
          challenge=_GAP, soft=True, penalty=1),
    _case("class-gaps", "Ca preferință, evită ferestrele dintre lecțiile clasei 9A.",
          tt.ConstraintType.MINIMIZE_CLASS_GAPS, tt.MinimizeClassGaps("class"), challenge=_GAP, soft=True, penalty=1),
    _case("teacher-gaps", "Ca preferință, evită ferestrele dintre lecțiile Anei Ionescu.",
          tt.ConstraintType.MINIMIZE_TEACHER_GAPS, tt.MinimizeTeacherGaps("teacher"), challenge=_GAP, soft=True, penalty=1),
)
