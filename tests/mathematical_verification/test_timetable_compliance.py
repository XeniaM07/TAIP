from dataclasses import replace
import unittest

from taip.benchmark.pilot_cases import PILOT_CASES
from taip.common.timetable_contracts import LessonAssignment, TimetableCompliance, TimetableProblemSnapshot, TimetableSolution
from taip.mathematical_verification.timetable_verifier import TimetableVerifier


class TimetableComplianceTests(unittest.TestCase):
    def setUp(self):
        case = next(case for case in PILOT_CASES if case.case_id == "class-gaps")
        self.data = case.data
        self.verifier = TimetableVerifier()

    def verify(self, assignments, data=None, *, snapshot_id="snapshot"):
        snapshot = TimetableProblemSnapshot("snapshot", "draft", "problem", "model", 1, "", data or self.data)
        solution = TimetableSolution("solution", snapshot_id, "model", assignments)
        return self.verifier.verify(snapshot, solution)

    def test_multiple_hard_findings_count_the_same_lessons_once(self):
        data = replace(self.data, requirements=(replace(self.data.requirements[0], sessions_per_week=3),))
        result = self.verify((
            LessonAssignment("lesson", 0, "mon1", "lab"),
            LessonAssignment("lesson", 1, "mon1", "lab"),
            LessonAssignment("lesson", 2, "tue1", "lab"),
        ), data)
        self.assertEqual(result.status.value, "failed")
        self.assertGreaterEqual(len(result.violations), 3)
        self.assertEqual(result.compliance, TimetableCompliance(1, 3, 33.33))

    def test_missing_lesson_does_not_remove_credit_for_an_assigned_lesson(self):
        result = self.verify((LessonAssignment("lesson", 0, "mon1", "lab"),))
        self.assertEqual(result.compliance, TimetableCompliance(1, 2, 50))

    def test_duplicate_occurrence_receives_no_credit(self):
        result = self.verify((
            LessonAssignment("lesson", 0, "mon1", "lab"),
            LessonAssignment("lesson", 0, "mon2", "lab"),
            LessonAssignment("lesson", 1, "tue1", "lab"),
        ))
        self.assertEqual(result.compliance, TimetableCompliance(1, 2, 50))

    def test_preference_penalty_is_separate_from_compliance(self):
        result = self.verify((
            LessonAssignment("lesson", 0, "mon1", "lab"),
            LessonAssignment("lesson", 1, "mon3", "lab"),
        ))
        self.assertEqual(result.soft_penalty, 1)
        self.assertEqual(result.compliance, TimetableCompliance(2, 2, 100))

    def test_empty_requirement_set_has_no_compliance_score(self):
        data = replace(self.data, requirements=(), constraints=())
        result = self.verify((), data)
        self.assertIsNone(result.compliance)

    def test_extra_unknown_lesson_prevents_a_perfect_compliance_score(self):
        result = self.verify((
            LessonAssignment("lesson", 0, "mon1", "lab"),
            LessonAssignment("lesson", 1, "mon3", "lab"),
            LessonAssignment("unknown", 0, "tue1", "lab"),
        ))
        self.assertEqual(result.status.value, "failed")
        self.assertIsNone(result.compliance)

    def test_incomplete_or_unattributable_verification_has_no_score(self):
        assignments = (LessonAssignment("lesson", 0, "mon1", "lab"), LessonAssignment("lesson", 1, "mon2", "lab"))
        data = replace(self.data, rooms=(replace(self.data.rooms[0], capacity=None), *self.data.rooms[1:]))
        self.assertIsNone(self.verify(assignments, data).compliance)
        self.assertIsNone(self.verify(assignments, snapshot_id="other").compliance)
