from dataclasses import replace
import unittest

from taip.application.evidence import constraint_evidence
from taip.benchmark.pilot_cases import PILOT_CASES


class ConstraintEvidenceTests(unittest.TestCase):
    def test_exact_quote_missing_quote_and_manual_edit_have_distinct_statuses(self):
        case = next(case for case in PILOT_CASES if case.case_id == "teacher-unavailable")
        rule, = case.data.constraints
        edited = replace(case.data, constraints=(replace(rule, weight=2),))
        missing = replace(case.data, constraints=(replace(rule, source_text=None),))
        unmatched = replace(case.data, constraints=(replace(rule, source_text="A different sentence."),))
        self.assertEqual(constraint_evidence(case.prompt, case.data, case.data), {"rule": "matched"})
        self.assertEqual(constraint_evidence(case.prompt, missing, missing), {"rule": "missing"})
        self.assertEqual(constraint_evidence(case.prompt, unmatched, unmatched), {"rule": "unmatched"})
        self.assertEqual(constraint_evidence(case.prompt, edited, case.data), {"rule": "edited"})
        self.assertEqual(constraint_evidence(case.prompt, case.data, None), {"rule": "edited"})
