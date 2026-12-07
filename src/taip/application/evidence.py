"""Describe the provenance of each current configurable timetable rule."""

from taip.common.timetable_contracts import TimetableData


def constraint_evidence(
    prompt: str, current: TimetableData, extracted: TimetableData | None,
) -> dict[str, str]:
    originals = {rule.constraint_id: rule for rule in extracted.constraints} if extracted else {}
    evidence = {}
    for rule in current.constraints:
        quote = rule.source_text
        if originals.get(rule.constraint_id) != rule:
            status = "edited"
        elif not quote or not quote.strip():
            status = "missing"
        elif quote in prompt:
            status = "matched"
        else:
            status = "unmatched"
        evidence[rule.constraint_id] = status
    return evidence
