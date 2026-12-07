from dataclasses import replace
import unittest

from taip.benchmark.pilot import extraction_counts, verify_reference
from taip.benchmark.pilot_cases import PILOT_CASES
from taip.mathematical_verification.timetable_verifier import TimetableVerifier


class TimetablePilotTests(unittest.TestCase):
    def test_reference_candidates_match_expected_independent_labels(self):
        verifier = TimetableVerifier()
        self.assertEqual(len({case.case_id for case in PILOT_CASES}), 10)
        for case in PILOT_CASES:
            with self.subTest(case=case.case_id):
                for row in verify_reference(case, verifier):
                    self.assertTrue(row["matches_reference"], row)

    def test_constraint_comparison_uses_entities_and_periods_instead_of_generated_ids(self):
        case = next(case for case in PILOT_CASES if case.case_id == "teacher-unavailable")
        rule, = case.data.constraints
        observed = replace(
            case.data,
            teachers=(replace(case.data.teachers[0], teacher_id="other"),),
            time_slots=tuple(replace(slot, slot_id=f"x-{slot.slot_id}") for slot in case.data.time_slots),
            constraints=(replace(rule, constraint_id="new",
                                 parameters=replace(rule.parameters, teacher_id="other", slot_ids=("x-mon3",))),),
        )
        self.assertEqual(extraction_counts(case.data, observed), {
            "true_positives": 1, "false_positives": 0, "false_negatives": 0,
        })
