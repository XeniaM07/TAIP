"""Mockable application workflow, session repository, and per-model state."""

from __future__ import annotations

import json
import logging
from dataclasses import asdict, dataclass, field, replace
from datetime import UTC, datetime, timedelta
from enum import Enum
from threading import RLock
from time import perf_counter
from typing import Protocol
from uuid import uuid4

from taip.ai_integration.errors import AIProviderError, AIResponseError
from taip.common.ai_execution import (
    AIAttempt, AICallFailure, AICallOutcome, AIExecutionPort, classify_ai_failure,
)
from taip.common.timetable_contracts import (
    ClassUnavailable,
    ConstraintSeverity,
    ConstraintType,
    ExtractionProposal,
    LessonAssignment,
    MissingInformation,
    ModelRunResult,
    OriginalProblem,
    ProblemDraft,
    Room,
    SchoolClass,
    Subject,
    Teacher,
    TeachingRequirement,
    TimeSlot,
    TimetableData,
    TimetableProblemSnapshot,
    TimetableSolution,
    TimetableVerificationResult,
    Weekday,
)
from taip.common.timetable_protocols import (
    AIProviderFactoryPort,
    AIProviderPort,
    BenchmarkPort,
    ComparisonRun,
    EditOperation,
    ProblemManagementPort,
    VerificationPort,
)
from taip.mathematical_verification.timetable_verifier import TimetableVerifier
from taip.problem_management.repository import InMemoryProblemRepository
from taip.problem_management.service import TimetableProblemService
from taip.orchestration.timetable_execution import InlineAIExecution

logger = logging.getLogger(__name__)

MOCK_MODEL_IDS = ("gemini-mock", "groq-llama-mock", "llama-mock")
_MOCK_LEGACY_DEMO_PROMPT = (
    "Demonstrație TAIP cu date explicite: clasa Clasa 1 are 24 de elevi și clasa Clasa 2 are 22 de elevi. "
    "Disciplina este Matematică. Profesorul Profesor 1 predă la Clasa 1, iar Profesorul 2 predă la Clasa 2; "
    "ambii pot preda Matematică. Sălile Sala 1 și Sala 2 au fiecare capacitatea 30. "
    "Ziua este luni, cu intervalele luni-1, luni-2, luni-3 și luni-4. "
    "Cerințele sunt o oră de Matematică pe săptămână pentru fiecare clasă, cu profesorul indicat."
)
_MOCK_MONDAY_SLOTS = (
    TimeSlot("monday-1", Weekday.MONDAY, 1, "08:00", "08:50"),
    TimeSlot("monday-2", Weekday.MONDAY, 2, "09:00", "09:50"),
    TimeSlot("monday-3", Weekday.MONDAY, 3, "10:10", "11:00"),
    TimeSlot("monday-4", Weekday.MONDAY, 4, "11:10", "12:00"),
)
MOCK_DEMO_PROMPT = (
    "Schedule one Mathematics lesson per week for each of two classes. "
    "Class 1 has 24 students and is taught by Teacher 1. Class 2 has 22 students and is taught by Teacher 2. "
    "Both teachers teach Mathematics. Room 1 and Room 2 each seat 30 students. "
    "The available periods on Monday are "
) + ", ".join(f"{slot.period} ({slot.start_time}–{slot.end_time})" for slot in _MOCK_MONDAY_SLOTS) + "."
_MOCK_PREVIOUS_DEMO_WITH_CLOCKS = _MOCK_LEGACY_DEMO_PROMPT + " Programul de luni este " + ", ".join(
    f"luni-{slot.period} ({slot.start_time}–{slot.end_time})" for slot in _MOCK_MONDAY_SLOTS
) + "."


class WorkflowStatus(str, Enum):
    PENDING = "PENDING"
    EXTRACTING = "EXTRACTING"
    DRAFT = "DRAFT"
    CONFIRMED = "CONFIRMED"
    SOLVING = "SOLVING"
    COMPLETED = "COMPLETED"
    FAILED = "FAILED"


@dataclass
class _PendingDraftEdit:
    """Resume local port writes without regenerating commands or paid output."""

    edit_id: str
    operations: tuple[EditOperation, ...]
    revision_started: bool
    target_data: TimetableData
    applied_count: int = 0
    recorded_count: int = 0


@dataclass
class ModelWorkspace:
    model_id: str
    status: WorkflowStatus = WorkflowStatus.PENDING
    proposal: ExtractionProposal | None = None
    draft: ProblemDraft | None = None
    snapshot: TimetableProblemSnapshot | None = None
    snapshots: list[TimetableProblemSnapshot] = field(default_factory=list)
    solution: TimetableSolution | None = None
    solutions: list[TimetableSolution] = field(default_factory=list)
    verification: TimetableVerificationResult | None = None
    verifications: list[TimetableVerificationResult] = field(default_factory=list)
    extraction_duration_ms: float | None = None
    solving_duration_ms: float | None = None
    verification_duration_ms: float | None = None
    verification_durations_ms: list[float] = field(default_factory=list)
    error: str | None = None
    failure: AICallFailure | None = None
    attempts: list[AIAttempt] = field(default_factory=list)
    edit_count: int = 0
    problem_management: ProblemManagementPort | None = field(default=None, repr=False, compare=False, metadata={"serialize": False})
    _extraction_recorded: bool = field(default=False, repr=False, compare=False, metadata={"serialize": False})
    _solution_recorded: bool = field(default=False, repr=False, compare=False, metadata={"serialize": False})
    _verification_recorded: bool = field(default=False, repr=False, compare=False, metadata={"serialize": False})
    _pending_edit: _PendingDraftEdit | None = field(default=None, repr=False, compare=False, metadata={"serialize": False})
    _history_bytes: int = field(default=0, repr=False, compare=False, metadata={"serialize": False})
    _history_edit_operations: int = field(default=0, repr=False, compare=False, metadata={"serialize": False})
    _history_snapshot_admissions: int = field(default=0, repr=False, compare=False, metadata={"serialize": False})
    _history_reserved_bytes: int = field(default=0, repr=False, compare=False, metadata={"serialize": False})
    _pending_confirmation: str | None = field(default=None, repr=False, compare=False, metadata={"serialize": False})

    _TRANSITIONS = {
        WorkflowStatus.PENDING: {WorkflowStatus.EXTRACTING},
        WorkflowStatus.EXTRACTING: {WorkflowStatus.DRAFT, WorkflowStatus.FAILED},
        WorkflowStatus.DRAFT: {WorkflowStatus.EXTRACTING, WorkflowStatus.DRAFT, WorkflowStatus.CONFIRMED, WorkflowStatus.FAILED},
        WorkflowStatus.CONFIRMED: {WorkflowStatus.DRAFT, WorkflowStatus.SOLVING, WorkflowStatus.CONFIRMED, WorkflowStatus.FAILED},
        WorkflowStatus.SOLVING: {WorkflowStatus.COMPLETED, WorkflowStatus.FAILED},
        WorkflowStatus.COMPLETED: {WorkflowStatus.DRAFT, WorkflowStatus.SOLVING, WorkflowStatus.EXTRACTING, WorkflowStatus.FAILED},
        WorkflowStatus.FAILED: {WorkflowStatus.EXTRACTING, WorkflowStatus.DRAFT, WorkflowStatus.CONFIRMED, WorkflowStatus.COMPLETED, WorkflowStatus.FAILED},
    }

    def transition(self, next_status: WorkflowStatus) -> None:
        if next_status not in self._TRANSITIONS[self.status]:
            raise ValueError(f"Invalid workflow transition: {self.status.value} -> {next_status.value}.")
        previous = self.status
        self.status = next_status
        logger.info("workflow.transition model_id=%s from=%s to=%s", self.model_id, previous.value, next_status.value)


@dataclass
class WorkSession:
    session_id: str
    problem: OriginalProblem
    models: dict[str, ModelWorkspace]
    comparison_id: str
    benchmark: BenchmarkPort = field(repr=False, compare=False, metadata={"serialize": False})
    created_at: datetime = field(default_factory=lambda: datetime.now(UTC))
    last_accessed_at: datetime = field(default_factory=lambda: datetime.now(UTC))


class SessionRepository(Protocol):
    def create(self, session: WorkSession) -> None: ...
    def get(self, session_id: str) -> WorkSession: ...


class NoOpBenchmark(BenchmarkPort):
    """Fallback implementation for compositions that do not install benchmarking."""

    def record_run(self, comparison_id: str, result: ModelRunResult) -> None:
        self._runs[(comparison_id, result.model_id)] = result

    def compare(self, comparison_id: str, problem_id: str) -> ComparisonRun:
        return ComparisonRun(
            comparison_id,
            problem_id,
            tuple(value for (key, _), value in self._runs.items() if key == comparison_id),
        )

    def __init__(self) -> None:
        self._runs = {}


class InMemorySessionRepository:
    """Thread-safe, expiring storage. Process restart intentionally clears it."""

    def __init__(
        self, ttl: timedelta = timedelta(hours=2), *,
        max_sessions: int = 128, max_retained_bytes: int = 128 * 1024 * 1024,
    ) -> None:
        if any(type(value) is not int or value <= 0 for value in (max_sessions, max_retained_bytes)):
            raise ValueError("Session retention limits must be positive integers.")
        self.ttl = ttl
        self.max_sessions = max_sessions
        self.max_retained_bytes = max_retained_bytes
        self._sessions: dict[str, WorkSession] = {}
        self._retained_bytes: dict[str, int] = {}
        self._total_retained_bytes = 0
        self._lock = RLock()

    def _purge_expired(self, now: datetime) -> None:
        cutoff = now - self.ttl
        for key, session in tuple(self._sessions.items()):
            if session.last_accessed_at < cutoff:
                del self._sessions[key]
                self._total_retained_bytes -= self._retained_bytes.pop(key, 0)

    def create(self, session: WorkSession) -> None:
        with self._lock:
            self._purge_expired(datetime.now(UTC))
            if session.session_id in self._sessions:
                raise ValueError("Session already exists.")
            if len(self._sessions) >= self.max_sessions:
                raise ValueError("Session capacity limit reached. Wait for an existing session to expire.")
            charge = len(session.problem.prompt.encode("utf-8")) + 4096 + 2048 * len(session.models)
            self._check_retention_capacity(charge)
            self._sessions[session.session_id] = session
            self._retained_bytes[session.session_id] = charge
            self._total_retained_bytes += charge

    def get(self, session_id: str) -> WorkSession:
        with self._lock:
            now = datetime.now(UTC)
            self._purge_expired(now)
            try:
                session = self._sessions[session_id]
            except KeyError as error:
                raise KeyError("Session not found or expired.") from error
            session.last_accessed_at = now
            return session

    def reserve_history(self, session_id: str, delta_bytes: int) -> None:
        """Atomically admit retained history; negative deltas refund unused reservations."""
        if type(delta_bytes) is not int:
            raise ValueError("History byte reservation must be an integer.")
        with self._lock:
            self._purge_expired(datetime.now(UTC))
            if session_id not in self._sessions:
                raise KeyError("Session not found or expired.")
            if self._retained_bytes[session_id] + delta_bytes < 0:
                raise ValueError("History refund exceeds the retained reservation.")
            self._check_retention_capacity(delta_bytes)
            self._retained_bytes[session_id] += delta_bytes
            self._total_retained_bytes += delta_bytes

    def _check_retention_capacity(self, delta_bytes: int) -> None:
        if self._total_retained_bytes + delta_bytes > self.max_retained_bytes:
            raise ValueError("The session history capacity budget is exhausted. Wait for an existing session to expire.")


class MockTimetableProvider:
    """Deterministic provider for local flow demonstrations only."""

    def __init__(self, model_id: str) -> None:
        self.model_id = model_id

    def extract(self, problem: OriginalProblem) -> ExtractionProposal:
        prompt = problem.prompt.strip()
        if prompt == MOCK_DEMO_PROMPT:
            time_slots = _MOCK_MONDAY_SLOTS
            class_name, teacher_name, subject_name, room_name = "Class", "Teacher", "Mathematics", "Room"
        elif prompt in (_MOCK_LEGACY_DEMO_PROMPT, _MOCK_PREVIOUS_DEMO_WITH_CLOCKS):
            with_clocks = prompt == _MOCK_PREVIOUS_DEMO_WITH_CLOCKS
            time_slots = tuple(
                TimeSlot(f"luni-{slot.period}", slot.day, slot.period,
                         slot.start_time if with_clocks else None, slot.end_time if with_clocks else None)
                for slot in _MOCK_MONDAY_SLOTS
            )
            class_name, teacher_name, subject_name, room_name = "Clasa", "Profesor", "Matematică", "Sala"
        else:
            return ExtractionProposal(
                str(uuid4()), problem.problem_id, self.model_id, TimetableData(),
                missing_information=(MissingInformation(
                    "MOCK_FIXTURE_ONLY",
                    "Mock mode only extracts the documented demo prompt. No entities were inferred; enter explicit timetable data in the draft editor.",
                ),),
                raw_response="Mock provider did not interpret this prompt.",
            )
        data = TimetableData(
            classes=(SchoolClass("class-1", f"{class_name} 1", 24), SchoolClass("class-2", f"{class_name} 2", 22)),
            teachers=tuple(Teacher(f"teacher-{i}", f"{teacher_name} {i}", ("subject-1",)) for i in (1, 2)),
            subjects=(Subject("subject-1", subject_name),),
            rooms=tuple(Room(f"room-{i}", f"{room_name} {i}", 30) for i in (1, 2)),
            time_slots=time_slots,
            requirements=(
                TeachingRequirement("req-1", "class-1", "subject-1", "teacher-1", 1),
                TeachingRequirement("req-2", "class-2", "subject-1", "teacher-2", 1),
            ),
        )
        return ExtractionProposal(
            str(uuid4()), problem.problem_id, self.model_id, data,
            raw_response="Deterministic response for the exact documented mock fixture.",
        )

    def solve(self, snapshot: TimetableProblemSnapshot) -> TimetableSolution:
        rooms = snapshot.data.rooms
        slots = snapshot.data.time_slots
        if not rooms or not slots:
            raise ValueError("A timetable needs at least one room and time slot.")
        assignments = []
        index = 0
        for requirement in snapshot.data.requirements:
            for occurrence in range(requirement.sessions_per_week):
                if index >= len(slots):
                    raise ValueError("Mock solver ran out of available time slots.")
                assignments.append(LessonAssignment(
                    requirement.requirement_id, occurrence,
                    slots[index].slot_id, rooms[index % len(rooms)].room_id,
                ))
                index += 1
        return TimetableSolution(str(uuid4()), snapshot.snapshot_id, self.model_id, tuple(assignments))


class MockProviderFactory(AIProviderFactoryPort):
    MODEL_IDS = MOCK_MODEL_IDS

    def get_provider(self, model_id: str) -> MockTimetableProvider:
        if model_id not in self.MODEL_IDS and model_id != "gemma-mock":
            raise KeyError(f"Unknown model '{model_id}'.")
        return MockTimetableProvider(model_id)


class WorkflowService:
    """Facade for lifecycle operations; dependencies are supplied via ports."""

    MAX_HISTORY_BYTES = 32 * 1024 * 1024
    MAX_HISTORY_SNAPSHOTS = 100
    MAX_HISTORY_EDIT_OPERATIONS = 1000

    def __init__(
        self,
        sessions: SessionRepository,
        providers: AIProviderFactoryPort,
        verifier: VerificationPort,
        benchmark_factory=None,
        *,
        execution: AIExecutionPort | None = None,
        history_attempt_reservation_bytes: int = 4 * 1024 * 1024,
    ) -> None:
        self.sessions = sessions
        self.providers = providers
        self.verifier = verifier
        self.benchmark_factory = benchmark_factory
        self.execution = execution if execution is not None else InlineAIExecution()
        if type(history_attempt_reservation_bytes) is not int or history_attempt_reservation_bytes <= 0:
            raise ValueError("AI history reservation must be a positive byte limit.")
        self.history_attempt_reservation_bytes = history_attempt_reservation_bytes
        self.mock_demo_prompt = ""

    def create_session(self, prompt: str) -> WorkSession:
        if not prompt.strip():
            raise ValueError("Prompt cannot be empty.")
        session_id = str(uuid4())
        providers = self.providers
        model_ids = tuple(getattr(providers, "MODEL_IDS", MockProviderFactory.MODEL_IDS))
        session = WorkSession(
            session_id, OriginalProblem(session_id, prompt),
            {
                model_id: ModelWorkspace(
                    model_id,
                    problem_management=TimetableProblemService(InMemoryProblemRepository()),
                )
                for model_id in model_ids
            },
            str(uuid4()),
            self.benchmark_factory(session_id) if self.benchmark_factory else NoOpBenchmark(),
        )
        self.sessions.create(session)
        logger.info("session.created session_id=%s", session_id)
        return session

    def extract(self, session_id: str, model_ids: list[str] | None = None) -> WorkSession:
        session = self.sessions.get(session_id)
        if model_ids is not None and (type(model_ids) is not list or any(type(item) is not str for item in model_ids)):
            raise ValueError("Choose a list of configured models.")
        targets = list(session.models) if model_ids is None else model_ids.copy()
        if len(set(targets)) != len(targets):
            raise ValueError("Choose unique models.")
        # Validate the entire request and capacity before invoking any provider.
        workspaces = [self._workspace(session, model_id) for model_id in targets]
        pending = [workspace for workspace in workspaces if workspace.proposal is None]
        for workspace in pending:
            self._ensure_attempt_capacity(workspace)
        admitted = []
        try:
            for workspace in pending:
                self._reserve_ai_history(session, workspace)
                admitted.append(workspace)
        except Exception:
            for workspace in admitted:
                self._finish_ai_reservation(session, workspace)
            raise
        try:
            providers = {workspace.model_id: self.providers.get_provider(workspace.model_id) for workspace in pending}
            for workspace in workspaces:
                if workspace.proposal is None or not workspace._extraction_recorded or workspace.draft is None:
                    workspace.transition(WorkflowStatus.EXTRACTING)
            outcomes = self.execution.execute("extract", {
                model_id: lambda provider=provider: provider.extract(session.problem)
                for model_id, provider in providers.items()
            }) if providers else {}
        except Exception:
            for workspace in admitted:
                self._finish_ai_reservation(session, workspace)
            raise
        try:
            return self._commit_extraction_outcomes(session, workspaces, outcomes)
        finally:
            for workspace in admitted:
                self._finish_ai_reservation(session, workspace)

    def _commit_extraction_outcomes(self, session: WorkSession, workspaces: list[ModelWorkspace], outcomes) -> WorkSession:
        # Only provider calls run in the executor. State and benchmark writes stay serial.
        for workspace in workspaces:
            if workspace.status != WorkflowStatus.EXTRACTING:
                continue
            outcome = outcomes.get(workspace.model_id)
            if outcome is not None:
                proposal = outcome.result
                if outcome.failure is None and (
                    not isinstance(proposal, ExtractionProposal)
                    or proposal.model_id != workspace.model_id
                    or proposal.problem_id != session.problem.problem_id
                ):
                    outcome = self._invalid_outcome(outcome)
                self._record_attempt(session, workspace, "extract", outcome)
                self._finish_ai_reservation(session, workspace)
                workspace.extraction_duration_ms = outcome.duration_ms
                if outcome.failure is not None:
                    self._fail(session, workspace, outcome.failure, "extraction")
                    continue
                workspace.proposal = proposal
            try:
                assert workspace.proposal is not None and workspace.problem_management is not None
                if workspace.draft is None:
                    workspace.draft = workspace.problem_management.create_draft(workspace.proposal)
                if not workspace._extraction_recorded:
                    record_extraction = getattr(session.benchmark, "ensure_extraction_recorded", None) or getattr(session.benchmark, "record_extraction", None)
                    if record_extraction is not None:
                        record_extraction(session.comparison_id, workspace.proposal, workspace.extraction_duration_ms)
                    else:
                        session.benchmark.record_run(session.comparison_id, ModelRunResult(
                            model_id=workspace.model_id, proposal_id=workspace.proposal.proposal_id,
                        ))
                    workspace._extraction_recorded = True
                workspace.transition(WorkflowStatus.DRAFT)
                self._clear_failure(workspace)
            except Exception as error:
                self._fail(session, workspace, classify_ai_failure(error), "extraction")
        return session

    def edit_draft(self, session_id: str, model_id: str, data: TimetableData) -> ModelWorkspace:
        session = self.sessions.get(session_id)
        workspace = self._workspace(session, model_id)
        if workspace.draft is None or workspace.status not in (
            WorkflowStatus.DRAFT, WorkflowStatus.CONFIRMED, WorkflowStatus.COMPLETED, WorkflowStatus.FAILED,
        ):
            raise ValueError("Extract a draft before editing it.")
        assert workspace.problem_management is not None
        self._validate_unique_ids(data)
        if workspace._pending_confirmation is not None:
            raise ValueError("Retry the pending confirmation before editing the draft.")
        if workspace._pending_edit is not None:
            # A retry uses its existing reservation; a different requested target
            # must be admitted before replay can mutate either local port.
            if data != workspace._pending_edit.target_data:
                planned = self._plan_draft_operations(workspace._pending_edit.target_data, data)
                charge = self._ensure_edit_capacity(workspace, workspace._pending_edit.target_data, data, planned)
                self._reserve_history_bytes(session, charge)
                workspace._history_reserved_bytes += charge
            try:
                self._commit_pending_edit(session, workspace)
            except Exception:
                self._finish_ai_reservation(session, workspace)
                raise
        operations = self._plan_draft_operations(workspace.draft.data, data)
        if not operations:
            self._finish_ai_reservation(session, workspace)
            return workspace
        try:
            # A new target may already have reserved this charge before pending
            # recovery. Do not count that reservation twice during admission.
            charge = self._edit_history_charge(workspace.draft.data, data, operations)
            if not workspace._history_reserved_bytes:
                self._ensure_edit_capacity(workspace, workspace.draft.data, data, operations)
            self._retain_history(session, workspace, charge)
        finally:
            self._finish_ai_reservation(session, workspace)
        workspace._history_edit_operations += len(operations)
        workspace._pending_edit = _PendingDraftEdit(
            edit_id=str(uuid4()), operations=tuple(operations),
            revision_started=workspace.snapshot is None,
            target_data=data,
        )
        # Invalidate current results before touching either local port. Immutable
        # histories remain available even if a subsequent write needs replay.
        workspace.snapshot = None
        workspace.solution = None
        workspace.verification = None
        workspace.solving_duration_ms = None
        workspace.verification_duration_ms = None
        workspace._solution_recorded = False
        workspace._verification_recorded = False
        workspace.transition(WorkflowStatus.DRAFT)
        self._commit_pending_edit(session, workspace)
        logger.info("session.draft_edited session_id=%s model_id=%s revision=%s", session_id, model_id, workspace.draft.revision)
        return workspace

    def _commit_pending_edit(self, session: WorkSession, workspace: ModelWorkspace) -> None:
        pending = workspace._pending_edit
        assert pending is not None and workspace.problem_management is not None and workspace.draft is not None
        try:
            if not pending.revision_started:
                ensure_revision = getattr(session.benchmark, "ensure_revision_started", None)
                start_revision = getattr(session.benchmark, "start_revision", None)
                if ensure_revision is not None:
                    ensure_revision(session.comparison_id, workspace.model_id, pending.edit_id)
                elif start_revision is not None:
                    start_revision(session.comparison_id, workspace.model_id)
                pending.revision_started = True
            for index, operation in enumerate(pending.operations):
                if pending.applied_count <= index:
                    current = workspace.problem_management.get_draft(workspace.draft.draft_id)
                    if not self._operation_already_applied(current.data, operation):
                        workspace.problem_management.apply_edit(workspace.draft.draft_id, operation)
                    pending.applied_count += 1
                    workspace.edit_count += 1
                    workspace.draft = workspace.problem_management.get_draft(workspace.draft.draft_id)
                if pending.recorded_count <= index:
                    record_edit = getattr(session.benchmark, "ensure_edit_recorded", None) or getattr(session.benchmark, "record_edit", None)
                    if record_edit is not None:
                        record_edit(session.comparison_id, workspace.model_id, operation)
                    pending.recorded_count += 1
            workspace._pending_edit = None
            if workspace.status != WorkflowStatus.DRAFT:
                workspace.transition(WorkflowStatus.DRAFT)
            self._clear_failure(workspace)
        except Exception as error:
            # A port may have persisted an operation before raising. Refresh the
            # public draft now; its planned operation is checked on explicit replay.
            workspace.draft = workspace.problem_management.get_draft(workspace.draft.draft_id)
            self._fail(session, workspace, classify_ai_failure(error), "draft_edit")
            raise

    def confirm(self, session_id: str, model_id: str) -> ModelWorkspace:
        session = self.sessions.get(session_id)
        workspace = self._workspace(session, model_id)
        if workspace.draft is None:
            raise ValueError("Extract a draft before confirming it.")
        if workspace._pending_edit is not None:
            raise ValueError("Retry the pending draft edit before confirming it.")
        if workspace.snapshot is not None:
            return workspace
        if workspace.status != WorkflowStatus.DRAFT:
            raise ValueError("Only a changed draft can be confirmed.")
        assert workspace.problem_management is not None
        ensure_confirmed = getattr(workspace.problem_management, "ensure_confirmed", None)
        if workspace._pending_confirmation is None:
            validation = workspace.problem_management.validate(workspace.draft.draft_id)
            if not validation.valid:
                codes = ", ".join(sorted({issue.code for issue in validation.issues}))
                raise ValueError(f"Cannot confirm an invalid draft. Repair its validation errors first: {codes}")
            self._ensure_snapshot_capacity(workspace)
            charge = self._history_size(workspace.draft.data) + len(session.problem.prompt.encode("utf-8")) + 1024
            self._ensure_history_capacity(workspace, charge)
            # A known validation failure consumes no admission. An ambiguous
            # local write keeps one stable reservation until explicit replay.
            self._retain_history(session, workspace, charge)
            workspace._history_snapshot_admissions += 1
            if ensure_confirmed is not None:
                workspace._pending_confirmation = str(uuid4())
        if ensure_confirmed is not None:
            workspace.snapshot = ensure_confirmed(
                workspace.draft.draft_id, session.problem.prompt, workspace._pending_confirmation,
            )
        else:
            workspace.snapshot = workspace.problem_management.confirm(workspace.draft.draft_id, session.problem.prompt)
        workspace.snapshots.append(workspace.snapshot)
        workspace._pending_confirmation = None
        workspace.transition(WorkflowStatus.CONFIRMED)
        self._clear_failure(workspace)
        logger.info("session.confirmed session_id=%s model_id=%s version=%s", session_id, model_id, workspace.snapshot.version)
        return workspace

    def solve(self, session_id: str, model_id: str) -> ModelWorkspace:
        session = self.sessions.get(session_id)
        workspace = self._workspace(session, model_id)
        if workspace._pending_edit is not None:
            raise ValueError("Retry the pending draft edit before solving it.")
        if workspace.status == WorkflowStatus.COMPLETED and workspace.solution is not None:
            return workspace
        if workspace.snapshot is None or workspace.status not in (WorkflowStatus.CONFIRMED, WorkflowStatus.FAILED):
            raise ValueError("Confirm the draft before solving.")
        if workspace.solution is None:
            self._ensure_attempt_capacity(workspace)
            self._reserve_ai_history(session, workspace)
        if workspace.status == WorkflowStatus.FAILED:
            workspace.transition(WorkflowStatus.CONFIRMED)
        workspace.transition(WorkflowStatus.SOLVING)
        try:
            if workspace.solution is None:
                provider = self.providers.get_provider(model_id)
                snapshot = workspace.snapshot
                outcome = self.execution.execute("solve", {model_id: lambda: provider.solve(snapshot)})[model_id]
                solution = outcome.result
                if outcome.failure is None and (
                    not isinstance(solution, TimetableSolution)
                    or solution.model_id != model_id or solution.snapshot_id != snapshot.snapshot_id
                ):
                    outcome = self._invalid_outcome(outcome)
                self._record_attempt(session, workspace, "solve", outcome)
                workspace.solving_duration_ms = outcome.duration_ms
                if outcome.failure is not None:
                    self._fail(session, workspace, outcome.failure, "solve")
                    if outcome.exception is not None:
                        raise outcome.exception
                    raise AIProviderError(outcome.failure.code, retry_after_seconds=outcome.failure.retry_after_seconds)
                # Preserve paid output before any local operation can fail.
                workspace.solution = solution
                workspace.solutions.append(solution)
                self._retain_history(session, workspace, self._history_size(solution))
            if not workspace._solution_recorded:
                record_solution = getattr(session.benchmark, "ensure_solution_recorded", None) or getattr(session.benchmark, "record_solution", None)
                if record_solution is not None:
                    record_solution(session.comparison_id, workspace.solution, workspace.solving_duration_ms or 0)
                else:
                    session.benchmark.record_run(session.comparison_id, self._summary(workspace))
                workspace._solution_recorded = True
            workspace.transition(WorkflowStatus.COMPLETED)
            self._clear_failure(workspace)
        except Exception as error:
            if workspace.status != WorkflowStatus.FAILED:
                self._fail(session, workspace, classify_ai_failure(error), "solve")
            raise
        finally:
            self._finish_ai_reservation(session, workspace)
        return workspace

    def verify(self, session_id: str, model_id: str) -> ModelWorkspace:
        session = self.sessions.get(session_id)
        workspace = self._workspace(session, model_id)
        if workspace.snapshot is None or workspace.solution is None or not workspace._solution_recorded:
            raise ValueError("Solve the confirmed draft before verification.")
        if workspace.verification is not None and workspace._verification_recorded:
            return workspace
        if workspace.verification is None:
            self._ensure_history_capacity(workspace, 1024 * 1024)
            self._reserve_history_bytes(session, 1024 * 1024)
            workspace._history_reserved_bytes += 1024 * 1024
        try:
            if workspace.verification is None:
                started = perf_counter()
                workspace.verification = self.verifier.verify(workspace.snapshot, workspace.solution)
                workspace.verification_duration_ms = round((perf_counter() - started) * 1000, 3)
                workspace.verifications.append(workspace.verification)
                self._retain_history(session, workspace, self._history_size(workspace.verification))
                workspace.verification_durations_ms.append(workspace.verification_duration_ms)
            result = workspace.verification
            duration_ms = workspace.verification_duration_ms
            record_verification = getattr(session.benchmark, "ensure_verification_recorded", None) or getattr(session.benchmark, "record_verification", None)
            if record_verification is not None:
                record_verification(session.comparison_id, model_id, result, duration_ms=duration_ms)
            elif isinstance(session.benchmark, NoOpBenchmark):
                session.benchmark.record_run(session.comparison_id, self._summary(workspace))
            workspace._verification_recorded = True
            if workspace.status == WorkflowStatus.FAILED:
                workspace.transition(WorkflowStatus.COMPLETED)
            self._clear_failure(workspace)
        except Exception as error:
            self._fail(session, workspace, classify_ai_failure(error), "verification")
            raise
        finally:
            self._finish_ai_reservation(session, workspace)
        logger.info("session.verified session_id=%s model_id=%s status=%s", session_id, model_id, result.status.value)
        return workspace

    def compare(self, session_id: str) -> ComparisonRun:
        session = self.sessions.get(session_id)
        comparison = session.benchmark.compare(session.comparison_id, session.problem.problem_id)
        existing = {item.model_id: item for item in comparison.model_runs}
        # Merge every workspace into the benchmark's metrics, including failed and pending models.
        summaries = []
        for model_id, workspace in session.models.items():
            summary = self._summary(workspace)
            current = existing.get(model_id)
            if current is not None:
                summary = replace(current, **{
                    name: getattr(summary, name)
                    for name in ("proposal_id", "snapshot_id", "solution_id", "verification_status", "error", "edit_count", "solving_duration_ms")
                })
            summaries.append(summary)
        return ComparisonRun(comparison.comparison_id, comparison.problem_id, tuple(summaries))

    def comparison_report(self, session_id: str):
        """Detailed reporting is an optional capability beyond the shared benchmark port."""
        session = self.sessions.get(session_id)
        compare_runs = getattr(session.benchmark, "compare_runs", None)
        return compare_runs(session.comparison_id, session.problem.problem_id) if compare_runs is not None else None

    @staticmethod
    def _summary(workspace: ModelWorkspace) -> ModelRunResult:
        return ModelRunResult(
            model_id=workspace.model_id,
            proposal_id=workspace.proposal.proposal_id if workspace.proposal else None,
            snapshot_id=workspace.snapshot.snapshot_id if workspace.snapshot else None,
            solution_id=workspace.solution.solution_id if workspace.solution else None,
            verification_status=workspace.verification.status if workspace.verification else None,
            extraction_duration_ms=round(workspace.extraction_duration_ms) if workspace.extraction_duration_ms is not None else None,
            solving_duration_ms=round(workspace.solving_duration_ms) if workspace.solving_duration_ms is not None else None,
            edit_count=workspace.edit_count, error=workspace.error,
        )

    def _record_attempt(self, session: WorkSession, workspace: ModelWorkspace, operation: str, outcome: AICallOutcome) -> None:
        if not getattr(outcome, "attempted", True):
            return
        attempt = AIAttempt(
            attempt_id=str(uuid4()), operation=operation, model_id=workspace.model_id,
            snapshot_id=workspace.snapshot.snapshot_id if operation == "solve" and workspace.snapshot else None,
            duration_ms=outcome.duration_ms, failure=outcome.failure,
            invocation=outcome.invocation, raw_response=outcome.raw_response,
        )
        workspace.attempts.append(attempt)
        self._retain_history(session, workspace, self._history_size(attempt))
        if operation == "extract" and isinstance(outcome.result, ExtractionProposal):
            self._retain_history(session, workspace, self._history_size(outcome.result))

    def _ensure_attempt_capacity(self, workspace: ModelWorkspace) -> None:
        if len(workspace.attempts) >= 100:
            raise ValueError("This model has reached the session limit of 100 AI attempts. Create a new session.")
        self._ensure_history_capacity(workspace, self.history_attempt_reservation_bytes)

    @staticmethod
    def _history_size(value) -> int:
        """Conservatively account for retained domain data and private AI evidence."""
        payload = asdict(value)
        raw = payload.pop("raw_response", None)
        # Private raw text is served in bounded chunks. Counting its escaped
        # whole-response JSON size would charge control characters six times
        # and could exceed a pre-admitted paid result's reservation.
        raw_bytes = len(raw.encode("utf-8")) + 64 if raw is not None else 0
        return len(json.dumps(payload, ensure_ascii=False, separators=(",", ":")).encode("utf-8")) + raw_bytes

    @classmethod
    def _ensure_history_capacity(cls, workspace: ModelWorkspace, extra_bytes: int) -> None:
        if workspace._history_bytes + workspace._history_reserved_bytes + extra_bytes > cls.MAX_HISTORY_BYTES:
            raise ValueError("This model has reached the session history byte limit. Create a new session.")

    def _reserve_history_bytes(self, session: WorkSession, delta_bytes: int) -> None:
        reserve = getattr(self.sessions, "reserve_history", None)
        if reserve is not None:
            reserve(session.session_id, delta_bytes)

    def _retain_history(self, session: WorkSession, workspace: ModelWorkspace, charge: int) -> None:
        reserved = min(workspace._history_reserved_bytes, charge)
        extra = charge - reserved
        self._ensure_history_capacity(workspace, extra)
        if extra:
            self._reserve_history_bytes(session, extra)
        workspace._history_reserved_bytes -= reserved
        workspace._history_bytes += charge

    def _reserve_ai_history(self, session: WorkSession, workspace: ModelWorkspace) -> None:
        self._ensure_history_capacity(workspace, self.history_attempt_reservation_bytes)
        self._reserve_history_bytes(session, self.history_attempt_reservation_bytes)
        workspace._history_reserved_bytes += self.history_attempt_reservation_bytes

    def _finish_ai_reservation(self, session: WorkSession, workspace: ModelWorkspace) -> None:
        if workspace._history_reserved_bytes:
            self._reserve_history_bytes(session, -workspace._history_reserved_bytes)
            workspace._history_reserved_bytes = 0

    @classmethod
    def _ensure_snapshot_capacity(cls, workspace: ModelWorkspace) -> None:
        if workspace._history_snapshot_admissions >= cls.MAX_HISTORY_SNAPSHOTS:
            raise ValueError("This model has reached the session limit of 100 history snapshots. Create a new session.")

    @classmethod
    def _ensure_edit_capacity(cls, workspace: ModelWorkspace, current: TimetableData, data: TimetableData, operations: list[EditOperation]) -> int:
        if not operations:
            return 0
        cls._ensure_snapshot_capacity(workspace)
        if workspace._history_edit_operations + len(operations) > cls.MAX_HISTORY_EDIT_OPERATIONS:
            raise ValueError("This model has reached the session history edit limit. Create a new session.")
        # Each command retains a PM memento and benchmark audit JSON. Include
        # intermediate collections, even though immutable rows normally share memory.
        charge = cls._edit_history_charge(current, data, operations)
        cls._ensure_history_capacity(workspace, charge)
        return charge

    @classmethod
    def _edit_history_charge(cls, current: TimetableData, data: TimetableData, operations: list[EditOperation]) -> int:
        data_bytes = cls._history_size(current) + cls._history_size(data)
        return sum(data_bytes + cls._history_size(operation) + 512 for operation in operations)

    @staticmethod
    def _invalid_outcome(outcome: AICallOutcome) -> AICallOutcome:
        message = "The AI response does not match the requested workflow."
        return replace(
            outcome, failure=AICallFailure("invalid_response", message),
            exception=AIResponseError("invalid_response", "$", message),
        )

    @staticmethod
    def _clear_failure(workspace: ModelWorkspace) -> None:
        workspace.error = None
        workspace.failure = None

    @staticmethod
    def _fail(session: WorkSession, workspace: ModelWorkspace, failure: AICallFailure, operation: str) -> None:
        workspace.transition(WorkflowStatus.FAILED)
        workspace.failure = failure
        workspace.error = failure.message
        logger.error("session.%s_failed session_id=%s model_id=%s code=%s", operation, session.session_id, workspace.model_id, failure.code)

    @staticmethod
    def _workspace(session: WorkSession, model_id: str) -> ModelWorkspace:
        try:
            return session.models[model_id]
        except KeyError as error:
            raise KeyError(f"Unknown model '{model_id}'.") from error

    _EDIT_COLLECTIONS = {
        "class": ("classes", "class_id"),
        "teacher": ("teachers", "teacher_id"),
        "subject": ("subjects", "subject_id"),
        "room": ("rooms", "room_id"),
        "time_slot": ("time_slots", "slot_id"),
        "requirement": ("requirements", "requirement_id"),
        "constraint": ("constraints", "constraint_id"),
    }

    @staticmethod
    def _encode_entity(entity) -> str:
        def normalize(value):
            if hasattr(value, "value"):
                return value.value
            if isinstance(value, dict):
                return {key: normalize(item) for key, item in value.items()}
            if isinstance(value, (tuple, list)):
                return [normalize(item) for item in value]
            return value
        return json.dumps(normalize(asdict(entity)))

    @classmethod
    def _operation_already_applied(cls, data: TimetableData, operation: EditOperation) -> bool:
        collection, id_field = cls._EDIT_COLLECTIONS[operation.entity_type]
        entity = next((item for item in getattr(data, collection) if getattr(item, id_field) == operation.entity_id), None)
        if operation.action == "remove":
            return entity is None
        return entity is not None and cls._encode_entity(entity) == operation.after_json

    @classmethod
    def _plan_draft_operations(cls, current: TimetableData, data: TimetableData) -> list[EditOperation]:
        """Create stable, replayable commands without mutating either local port."""
        cls._validate_unique_ids(data)
        operations: list[EditOperation] = []
        for entity_type, (collection, id_field) in cls._EDIT_COLLECTIONS.items():
            before_by_id = {}
            duplicate_ids = set()
            for item in getattr(current, collection):
                entity_id = getattr(item, id_field)
                if entity_id in before_by_id:
                    duplicate_ids.add(entity_id)
                else:
                    before_by_id[entity_id] = item
            after_by_id = {getattr(item, id_field): item for item in getattr(data, collection)}
            for entity_id, old in before_by_id.items():
                if entity_id in duplicate_ids:
                    # PM remove commands explicitly remove every matching ID.
                    # before_json identifies its first row for optimistic validation;
                    # the untouched proposal retains every original ambiguous row.
                    operations.append(EditOperation(str(uuid4()), entity_type, entity_id, "remove", cls._encode_entity(old), None))
                    if entity_id in after_by_id:
                        operations.append(EditOperation(str(uuid4()), entity_type, entity_id, "add", None, cls._encode_entity(after_by_id[entity_id])))
                elif entity_id not in after_by_id:
                    operations.append(EditOperation(str(uuid4()), entity_type, entity_id, "remove", cls._encode_entity(old), None))
                elif old != after_by_id[entity_id]:
                    operations.append(EditOperation(str(uuid4()), entity_type, entity_id, "update", cls._encode_entity(old), cls._encode_entity(after_by_id[entity_id])))
            for entity_id, new in after_by_id.items():
                if entity_id not in before_by_id:
                    operations.append(EditOperation(str(uuid4()), entity_type, entity_id, "add", None, cls._encode_entity(new)))
        return operations

    @classmethod
    def _validate_unique_ids(cls, data: TimetableData) -> None:
        for collection, id_field in cls._EDIT_COLLECTIONS.values():
            seen = set()
            for item in getattr(data, collection):
                entity_id = getattr(item, id_field)
                if entity_id in seen:
                    raise ValueError(f"Duplicate IDs in {collection} are not allowed in a draft replacement.")
                seen.add(entity_id)


def build_default_service() -> WorkflowService:
    service = WorkflowService(
        InMemorySessionRepository(), MockProviderFactory(), TimetableVerifier(),
    )
    service.mock_demo_prompt = MOCK_DEMO_PROMPT
    return service
