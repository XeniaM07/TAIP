"""Reproducible extraction, controlled solving, and verifier reference checks."""

from collections import Counter
from dataclasses import fields
from time import perf_counter

from taip.benchmark.pilot_cases import PilotCase
from taip.common import timetable_contracts as tt
from taip.common.timetable_protocols import AIProviderPort, VerificationPort


def _snapshot(case: PilotCase, model_id: str) -> tt.TimetableProblemSnapshot:
    return tt.TimetableProblemSnapshot(
        case.case_id, case.case_id, case.case_id, model_id, 1, case.prompt, case.data,
    )


def verify_reference(case: PilotCase, verifier: VerificationPort) -> list[dict]:
    snapshot = _snapshot(case, "reference")
    rows = []
    for challenge in (False, True):
        label = "challenge" if challenge else "valid"
        result = verifier.verify(snapshot, tt.TimetableSolution(
            label, snapshot.snapshot_id, snapshot.model_id, case.candidate(challenge=challenge),
        ))
        expected_status = case.expected_status if challenge else "verified"
        expected_penalty = case.expected_penalty if challenge else 0
        rows.append({
            "case_id": case.case_id, "candidate": label,
            "expected_status": expected_status, "expected_penalty": expected_penalty,
            "status": result.status.value, "penalty": result.soft_penalty,
            "violation_codes": [violation.code for violation in result.violations],
            "matches_reference": (
                result.status.value == expected_status
                and (expected_penalty is None or expected_penalty == result.soft_penalty)
            ),
        })
    return rows


def _normalized_name(name: str) -> str:
    return " ".join(name.casefold().split())


def _rule_counts(data: tt.TimetableData) -> Counter:
    classes = {item.class_id: _normalized_name(item.name) for item in data.classes}
    teachers = {item.teacher_id: _normalized_name(item.name) for item in data.teachers}
    subjects = {item.subject_id: _normalized_name(item.name) for item in data.subjects}
    rooms = {item.room_id: _normalized_name(item.name) for item in data.rooms}
    slots = {item.slot_id: (item.day.value, item.period) for item in data.time_slots}
    requirements = {
        item.requirement_id: (
            classes.get(item.class_id), subjects.get(item.subject_id), teachers.get(item.teacher_id),
        ) for item in data.requirements
    }
    references = {
        "class_id": classes, "teacher_id": teachers, "room_id": rooms,
        "requirement_id": requirements,
    }

    def parameter(name: str, value):
        if name == "slot_ids":
            return frozenset(slots.get(item, ("unresolved", item)) for item in value)
        if name in references and value is not None:
            return references[name].get(value, ("unresolved", value))
        return value

    return Counter(
        (
            rule.type, rule.severity, rule.weight if rule.severity == tt.ConstraintSeverity.SOFT else 1,
            tuple((field.name, parameter(field.name, getattr(rule.parameters, field.name)))
                  for field in fields(rule.parameters)),
        )
        for rule in data.constraints
    )


def extraction_counts(reference: tt.TimetableData, observed: tt.TimetableData) -> dict[str, int]:
    expected, actual = _rule_counts(reference), _rule_counts(observed)
    return {
        "true_positives": sum((expected & actual).values()),
        "false_positives": sum((actual - expected).values()),
        "false_negatives": sum((expected - actual).values()),
    }


def run_case(case: PilotCase, provider: AIProviderPort, verifier: VerificationPort) -> dict:
    row = {"case_id": case.case_id, "model_id": provider.model_id}
    started = perf_counter()
    try:
        proposal = provider.extract(tt.OriginalProblem(case.case_id, case.prompt))
        row["extraction"] = extraction_counts(case.data, proposal.data)
    except Exception as error:
        row["extraction_error"] = getattr(error, "code", "unexpected_error")
    row["extraction_ms"] = round((perf_counter() - started) * 1000)

    # Every solver receives the same labelled inputs, even if its own extraction failed.
    snapshot = _snapshot(case, provider.model_id)
    started = perf_counter()
    try:
        solution = provider.solve(snapshot)
    except Exception as error:
        row["solving_error"] = getattr(error, "code", "unexpected_error")
        solution = None
    row["solving_ms"] = round((perf_counter() - started) * 1000)

    if solution is not None:
        result = verifier.verify(snapshot, solution)
        row.update(
            verification_status=result.status.value,
            hard_violations=sum(item.severity == tt.ConstraintSeverity.HARD for item in result.violations),
            soft_penalty=result.soft_penalty,
            assignments=[
                {"requirement_id": lesson.requirement_id, "occurrence": lesson.occurrence,
                 "slot_id": lesson.slot_id, "room_id": lesson.room_id}
                for lesson in solution.assignments
            ],
        )
    return row


def summarize(rows: list[dict]) -> dict:
    counts = Counter()
    for row in rows:
        counts.update(row.get("extraction", {}))
    tp, fp, fn = (counts[key] for key in ("true_positives", "false_positives", "false_negatives"))
    statuses = Counter(row.get("verification_status") for row in rows if "verification_status" in row)

    def ratio(numerator: int, denominator: int) -> float | None:
        return numerator / denominator if denominator else None

    successful_extractions = sum("extraction" in row for row in rows)
    verified_penalties = [
        row["soft_penalty"] for row in rows
        if row.get("verification_status") == "verified" and row.get("soft_penalty") is not None
    ]
    means = {
        f"mean_{stage}_ms": sum(row[f"{stage}_ms"] for row in rows) / len(rows) if rows else None
        for stage in ("extraction", "solving")
    }
    return {
        "cases": len(rows),
        "extraction_errors": len(rows) - successful_extractions,
        "solver_errors": sum("solving_error" in row for row in rows),
        "extraction_precision": ratio(tp, tp + fp),
        "extraction_recall": ratio(tp, tp + fn),
        "extraction_f1": ratio(2 * tp, 2 * tp + fp + fn),
        "verification_statuses": dict(statuses),
        "verified_fraction": ratio(statuses["verified"], len(rows)),
        "blocked_candidates": statuses["failed"],
        "hard_violations": sum(row.get("hard_violations", 0) for row in rows),
        "mean_verified_soft_penalty": ratio(sum(verified_penalties), len(verified_penalties)),
        **means,
    }
