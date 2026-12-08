"""Offline checks for Cloudflare's bounded single-slot room patterns."""

from dataclasses import replace
import json
import unittest

from taip.ai_integration.cloudflare_rows import build_cloudflare_rows
from taip.ai_integration.config import ProviderConfig, ProviderKind
from taip.ai_integration.errors import AIResponseError
from taip.ai_integration.providers import CloudflareTimetableAdapter
import taip.common.timetable_contracts as tt
from taip.mathematical_verification.timetable_verifier import TimetableVerifier
from tests.ai_integration.test_providers import RecordingTransport, completion


def grid_data():
    hard = tt.ConstraintSeverity.HARD
    soft = tt.ConstraintSeverity.SOFT
    return tt.TimetableData(
        classes=(tt.SchoolClass("a", "9A", 26), tt.SchoolClass("b", "9B", 10)),
        teachers=(tt.Teacher("ana", "Ana", ("math",)), tt.Teacher("mihai", "Mihai", ("cs",))),
        subjects=(tt.Subject("math", "Math"), tt.Subject("cs", "CS")),
        rooms=(tt.Room("room", "Room 1", 19), tt.Room("lab", "Computer lab", 30, ("computers",))),
        time_slots=(tt.TimeSlot("tue", tt.Weekday.TUESDAY, 1), tt.TimeSlot("mon2", tt.Weekday.MONDAY, 2),
                    tt.TimeSlot("mon1", tt.Weekday.MONDAY, 1)),
        requirements=(tt.TeachingRequirement("comp", "b", "cs", "mihai", 1),
                      tt.TeachingRequirement("algebra", "a", "math", "ana", 2)),
        constraints=(
            tt.TimetableConstraint("teacher", tt.ConstraintType.TEACHER_UNAVAILABLE, hard,
                                   tt.TeacherUnavailable("ana", ("mon1",))),
            tt.TimetableConstraint("class", tt.ConstraintType.CLASS_UNAVAILABLE, hard,
                                   tt.ClassUnavailable("b", ("tue",))),
            tt.TimetableConstraint("room", tt.ConstraintType.ROOM_UNAVAILABLE, hard, tt.RoomUnavailable("lab", ("mon2",))),
            tt.TimetableConstraint("feature", tt.ConstraintType.ROOM_FEATURE_REQUIRED, hard,
                                   tt.RoomFeatureRequired("comp", "computers")),
            tt.TimetableConstraint("soft", tt.ConstraintType.TEACHER_PREFERRED_SLOTS, soft,
                                   tt.TeacherPreferredSlots("mihai", ("mon2",)), weight=2),
        ),
    )


def snapshot(data):
    return tt.TimetableProblemSnapshot("snapshot", "draft", "problem", "llama", 1, "Original prose", data)


class CloudflareRowTests(unittest.TestCase):
    def test_cells_match_unary_hard_rules_without_forbidding_soft_preferences(self):
        data = grid_data()
        grid = build_cloudflare_rows(data)
        self.assertEqual(grid.slots, {"S1": "mon1", "S2": "mon2", "S3": "tue"})
        self.assertEqual(grid.rooms, {"R1": "lab", "R2": "room"})
        self.assertEqual(grid.lessons, {"L1": "algebra", "L2": "comp"})
        instance = json.loads(grid.messages.user)
        self.assertEqual(instance["legal_patterns"], {
            "S1": ["L2/-", "-/-"], "S2": ["-/-"], "S3": ["L1/-", "-/-"],
        })
        for row, choices in grid.patterns.items():
            self.assertEqual(grid.schema["properties"][row], {"type": "string", "enum": choices})
        self.assertEqual(instance["rules"][-1], {"type": "teacher_preferred_slots", "severity": "soft",
                                                 "weight": 2, "teacher_id": "mihai", "slot_ids": ["S2"]})
        self.assertNotIn("occurrence", grid.messages.system)
        shuffled = replace(data, requirements=data.requirements[::-1], time_slots=data.time_slots[::-1], rooms=data.rooms[::-1])
        self.assertEqual(build_cloudflare_rows(shuffled), grid)
        for capacity, size in ((None, 26), (19, None), (26, 26)):
            variant = replace(data, rooms=(replace(data.rooms[0], capacity=capacity), data.rooms[1]),
                              classes=(replace(data.classes[0], student_count=size), data.classes[1]))
            allowed = build_cloudflare_rows(variant).patterns["S3"]
            self.assertTrue(any(pattern.split("/")[1] == "L1" for pattern in allowed))

    def test_soft_room_features_are_visible_even_when_room_names_do_not_identify_them(self):
        data = grid_data()
        rooms = tuple(replace(room, name="Classroom") for room in data.rooms)
        preference = replace(data.constraints[3], severity=tt.ConstraintSeverity.SOFT)
        grid = build_cloudflare_rows(replace(data, rooms=rooms, constraints=(preference,)))
        instance = json.loads(grid.messages.user)
        self.assertEqual(instance["rules"][0]["matching_rooms"], ["R1"])
        self.assertEqual(grid.rooms["R1"], "lab")
        self.assertTrue(any(code.split("/")[1] == "L2" for code in grid.patterns["S1"]))

    def test_bounds_prune_options_when_a_resource_needs_all_its_remaining_slots(self):
        data = grid_data()
        data = replace(data, rooms=(data.rooms[1],), constraints=(data.constraints[0],))
        rows = build_cloudflare_rows(data)
        self.assertEqual(rows.patterns, {"S1": ["L2"], "S2": ["L1"], "S3": ["L1"]})

    def test_every_model_choice_is_recorded_and_the_real_verifier_judges_it(self):
        data = replace(grid_data(), constraints=())
        raw = '{"S3":"L1/-","S2":"L1/-","S1":"L1/-"}'
        kind = ProviderKind.CLOUDFLARE
        config = ProviderConfig("llama", kind, "@cf/meta/llama-3.3-70b-instruct-fp8-fast", "synthetic",
                                use_json_schema=True, account_id="a" * 32, max_output_tokens=4096)
        wire = RecordingTransport(completion(kind, raw))
        records = []
        adapter = CloudflareTimetableAdapter(config, wire, observer=records.append)
        confirmed = snapshot(data)
        proposal = adapter.solve(confirmed)
        self.assertEqual(proposal.assignments, (
            tt.LessonAssignment("algebra", 0, "mon1", "lab"), tt.LessonAssignment("algebra", 1, "mon2", "lab"),
            tt.LessonAssignment("algebra", 2, "tue", "lab"),
        ))
        verdict = TimetableVerifier().verify(confirmed, proposal)
        self.assertEqual(verdict.status, tt.VerificationStatus.FAILED)
        codes = {v.code for v in verdict.violations}
        self.assertTrue({"assignment.occurrence_out_of_range", "requirement.missing_occurrence"} <= codes)
        self.assertFalse({"schedule.class_overlap", "schedule.teacher_overlap", "schedule.room_overlap"} & codes)
        self.assertEqual(records[0].raw_response, raw)
        request, = wire.requests
        self.assertEqual(request["body"]["max_tokens"], 4096)
        self.assertEqual(request["body"]["messages"][0]["content"], build_cloudflare_rows(data).messages.system)
        self.assertEqual(request["body"]["response_format"]["json_schema"], build_cloudflare_rows(data).schema)

    def test_invalid_or_unmappable_model_choices_fail_with_the_original_response(self):
        data = grid_data()
        grid = build_cloudflare_rows(data)
        for raw in ('{}', '{"S1":{},"S2":"-/-","S3":"-/-"}', '{"S1":"L9/-","S2":"-/-","S3":"-/-"}',
                    '{"S1":"L1/L1","S2":"-/-","S3":"-/-"}', '{"S1":"-/-","S1":"-/-","S2":"-/-","S3":"-/-"}'):
            with self.subTest(raw=raw), self.assertRaises(AIResponseError) as caught:
                grid.decode(raw, snapshot(data), "llama")
            self.assertEqual(caught.exception.raw_response, raw)

    def test_no_pattern_can_double_book_a_class_or_teacher_across_rooms(self):
        data = grid_data()
        extra = tt.TeachingRequirement("extra", "b", "math", "ana", 1)
        data = replace(data, constraints=(), requirements=(*data.requirements, extra),
                       rooms=tuple(replace(room, capacity=None) for room in data.rooms))
        grid = build_cloudflare_rows(data)
        lesson_data = json.loads(grid.messages.user)["lessons"]
        for patterns in grid.patterns.values():
            for pattern in patterns:
                entries = [lesson_data[label] for label in pattern.split("/") if label != "-"]
                for key in ("class", "teacher"):
                    self.assertEqual(len(entries), len({record[key] for record in entries}))

    def test_expensive_per_slot_products_fall_back_before_enumerating_them(self):
        data = grid_data()
        data = replace(data, constraints=(), rooms=tuple(tt.Room(str(i), str(i)) for i in range(4)),
                       time_slots=tuple(tt.TimeSlot(str(i), tt.Weekday.MONDAY, i + 1) for i in range(4)),
                       requirements=tuple(tt.TeachingRequirement(str(i), "a", "math", "ana", 1) for i in range(16)))
        self.assertIsNone(build_cloudflare_rows(data))

    def test_zero_large_sparse_and_overfull_problems_keep_the_assignment_list(self):
        data = grid_data()
        for variant in (replace(data, requirements=()), replace(data, time_slots=()),
                        replace(data, time_slots=data.time_slots * 20),
                        replace(data, time_slots=(data.time_slots[0],)),
                        replace(data, requirements=(replace(data.requirements[0], sessions_per_week=1),))):
            self.assertIsNone(build_cloudflare_rows(variant))
