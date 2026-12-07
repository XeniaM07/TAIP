"""Strategy interface and default policy for timetable verification."""

from abc import ABC, abstractmethod
from collections import Counter

from taip.common.timetable_contracts import (
    ConstraintSeverity,
    TimetableCompliance,
    TimetableProblemSnapshot,
    TimetableSolution,
    TimetableVerificationResult,
    VerificationStatus,
)
from taip.mathematical_verification.timetable_chain import (
    AssignmentIntegrityHandler,
    ConstraintVerificationHandler,
    ResourceConflictHandler,
    VerificationContext,
)


def _compliance(context: VerificationContext) -> TimetableCompliance | None:
    """Score only complete checks with enough evidence to attribute failures."""
    if context.inconclusive or context.stop_verification:
        return None

    expected = {
        (requirement.requirement_id, occurrence)
        for requirement in context.snapshot.data.requirements
        for occurrence in range(requirement.sessions_per_week)
    }
    if not expected:
        return None

    occurrences = Counter(
        (lesson.requirement_id, lesson.occurrence)
        for lesson in context.solution.assignments
        if type(lesson.occurrence) is int
    )
    affected = set()
    for violation in context.violations:
        if violation.severity != ConstraintSeverity.HARD:
            continue
        # These findings describe totals. Missing and duplicate occurrences are
        # scored directly, so an otherwise correct lesson still earns credit.
        if violation.code in {"requirement.lesson_count", "requirement.missing_occurrence"}:
            continue
        if not violation.lessons:
            return None
        affected.update((lesson.requirement_id, lesson.occurrence) for lesson in violation.lessons)

    compliant = sum(occurrences[key] == 1 and key not in affected for key in expected)
    if compliant == len(expected) and context.status != VerificationStatus.VERIFIED:
        return None
    return TimetableCompliance(compliant, len(expected), round(100 * compliant / len(expected), 2))


class TimetableVerificationStrategy(ABC):
    """Strategy contract for verifying timetable snapshots and solutions."""

    @abstractmethod
    def verify(
        self,
        snapshot: TimetableProblemSnapshot,
        solution: TimetableSolution,
    ) -> TimetableVerificationResult:
        ...


class DefaultTimetableVerificationStrategy(TimetableVerificationStrategy):
    """Apply structural, resource, and configured rule checks."""

    def verify(
        self,
        snapshot: TimetableProblemSnapshot,
        solution: TimetableSolution,
    ) -> TimetableVerificationResult:
        context = VerificationContext(snapshot=snapshot, solution=solution)
        integrity = AssignmentIntegrityHandler()
        conflicts = integrity.set_next(ResourceConflictHandler())
        conflicts.set_next(ConstraintVerificationHandler())
        integrity.handle(context)
        return TimetableVerificationResult(
            solution_id=solution.solution_id,
            snapshot_id=snapshot.snapshot_id,
            status=context.status,
            violations=tuple(context.violations),
            soft_penalty=context.soft_penalty,
            notes=tuple(dict.fromkeys(context.notes)),
            compliance=_compliance(context),
        )
