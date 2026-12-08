"""Verify the bundled timetable against the result displayed by the studio."""

import json
from pathlib import Path
import unittest

from fastapi.encoders import jsonable_encoder

from taip.ai_integration.response_codec import decode_timetable_data
from taip.common.timetable_contracts import LessonAssignment, TimetableProblemSnapshot, TimetableSolution
from taip.mathematical_verification.timetable_verifier import TimetableVerifier


class StudioExampleTests(unittest.TestCase):
    def test_displayed_verification_matches_canonical_verifier(self) -> None:
        path = Path(__file__).resolve().parents[2] / "frontend" / "src" / "example-week.json"
        example = json.loads(path.read_text(encoding="utf-8"))
        raw_solution = example["solution"]
        solution = TimetableSolution(
            solution_id=raw_solution["solution_id"],
            snapshot_id=raw_solution["snapshot_id"],
            model_id=raw_solution["model_id"],
            assignments=tuple(LessonAssignment(**row) for row in raw_solution["assignments"]),
        )
        snapshot = TimetableProblemSnapshot(
            snapshot_id=solution.snapshot_id,
            draft_id="studio-example",
            problem_id="studio-example",
            model_id=solution.model_id,
            version=1,
            original_prompt="",
            data=decode_timetable_data(example["data"]),
        )
        computed = jsonable_encoder(TimetableVerifier().verify(snapshot, solution))
        for field in ("status", "compliance", "violations", "soft_penalty", "notes"):
            with self.subTest(field=field):
                self.assertEqual(example["verification"][field], computed[field])
