"""Durable background work (AI-native Phase 4).

Agent runs and scheduled work are **jobs**: rows in the ``jobs`` table holding everything
needed to rebuild the work (a registered handler name plus JSON parameters, and who it acts
as). They are not in-memory closures, so a job survives restarts and redeploys.

How a job runs:
1. ``enqueue`` stores it and, when this process has a free slot, claims it and starts it at
   once on its own thread (named ``agent-run-<run id>`` for agent runs).
2. Otherwise it waits, and the **poller** (one thread per API process, started at start-up)
   claims it when a slot frees up or its ``run_after`` time comes. Any process can claim any
   job: a claim is a conditional update (``… WHERE status = 'queued'``), so two processes
   never take the same job, on PostgreSQL or SQLite.
3. The handler runs as the job's person (the role is re-read from ``users``, so a role change
   or deactivation applies to queued work).
4. While a job runs, the poller refreshes its ``heartbeat_at``. A running job whose heartbeat
   has stopped was cut off (a restart, a crash). The next poller recovers it: a job whose
   agent run never got going is queued again; one cut off part-way is marked failed with a
   plain message, because re-running a half-finished agent could repeat what it already did.

During a Render deploy the old and new processes overlap for a moment. The old one keeps
heartbeating the jobs it is running, so the new one does not take them.

**Leases and fencing (P0 T7, SR-14; ``PRODUCT_AUDIT.md`` §C2.3).** Every claim gets a new
``lease_token`` and a ``lease_expires_at`` (``LEASE`` ahead), which the heartbeat renews. Each
claim is recorded in ``job_attempts``. Every transaction a job makes on its own row or run (its
finish, failing its run, the agent runtime's timeline steps and run status) goes through
``fenced_session``: it first re-checks, inside the transaction and holding the row, that the
token still matches and at least ``FENCE_MARGIN`` of the lease is left, and transactions are
capped at ``TXN_LIMIT_SECONDS``. So a lease can't expire during a transaction that passed the
check, and recovery (which locks the row) waits until it commits. A worker that has lost its
lease gets ``LeaseLost`` and stops without writing. The agent runtime also calls
``ensure_lease`` before every model call, so it stops early when renewals have been failing.

Known limit until P1's resumable pipeline steps: services called by an agent's tools (for
example creating a proposal) open their own transactions, which aren't fenced; a tool call in
progress when the lease is lost can still commit its proposal. A proposal changes nothing until
a person approves it.
"""

from __future__ import annotations

import os
import socket
import threading
import time
import uuid
from collections.abc import Callable, Iterator
from contextlib import contextmanager
from contextvars import ContextVar
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone
from typing import Any

from sqlalchemy import and_, or_, select, text, update
from sqlalchemy.exc import IntegrityError

from config import get_settings
from core.access import Actor, acting_as, current_actor
from core.database import session_scope
from core.enums import AgentRunStatus, AgentStepKind, JobStatus
from core.exceptions import ResearchRoomError
from core.logging_config import get_logger
from core.models import AgentRun, AgentStep, Job, JobAttempt, User

log = get_logger("jobs")

HEARTBEAT_SECONDS = 15
ORPHAN_AFTER = timedelta(seconds=75)  # five missed heartbeats
POLL_SECONDS = 5.0
CUT_OFF_MESSAGE = "Cut off by a server restart before it finished. Start it again."
LEASE = ORPHAN_AFTER                      # a lease lasts five heartbeats unless renewed
FENCE_MARGIN = timedelta(seconds=15)      # a fenced transaction needs at least this much lease left
TXN_LIMIT_SECONDS = 10                    # ... and may last at most this long (less than the margin)
EARLY_STOP = timedelta(seconds=30)        # the runtime stops before a model call with less left


class LeaseLost(Exception):
    """This worker no longer holds the job's lease: stop at once and write nothing more."""


@dataclass(frozen=True)
class _Lease:
    job_id: int
    token: str


_current_lease: ContextVar[_Lease | None] = ContextVar("job_lease", default=None)


@contextmanager
def fenced_session(job_id: int, token: str) -> Iterator:
    """A transaction that commits only while ``token`` holds the job's lease (§C2.3).

    The check is a conditional update of the job row, so it also takes the row's lock until
    commit: renewal and recovery (both update the row) wait. Raises ``LeaseLost`` (nothing
    written) when the lease is gone or has less than ``FENCE_MARGIN`` left."""
    with session_scope() as s:
        dialect = s.get_bind().dialect
        if dialect.name == "postgresql":
            s.execute(text(f"SET LOCAL statement_timeout = '{TXN_LIMIT_SECONDS}s'"))
            if (dialect.server_version_info or (0,)) >= (17,):
                s.execute(text(f"SET LOCAL transaction_timeout = '{TXN_LIMIT_SECONDS}s'"))
            else:
                s.execute(text(f"SET LOCAL idle_in_transaction_session_timeout = '{TXN_LIMIT_SECONDS}s'"))
        held = s.execute(update(Job).where(Job.id == job_id, Job.lease_token == token,
                                           Job.lease_expires_at > _now() + FENCE_MARGIN)
                         .values(lease_token=Job.lease_token)).rowcount
        if held != 1:
            raise LeaseLost(f"job {job_id}: lease lost or about to expire")
        yield s


@contextmanager
def job_session() -> Iterator:
    """``fenced_session`` for the job this thread is running, or a plain transaction outside a
    job (a run started in the foreground, tests)."""
    lease = _current_lease.get()
    if lease is None:
        with session_scope() as s:
            yield s
    else:
        with fenced_session(lease.job_id, lease.token) as s:
            yield s


def ensure_lease() -> None:
    """Raise ``LeaseLost`` if the job this thread runs has lost its lease, or has less than
    ``EARLY_STOP`` left (renewals failing). Call before slow work such as a model call."""
    lease = _current_lease.get()
    if lease is None:
        return
    d = _dispatcher
    if d is not None and lease.job_id in d._lost:
        raise LeaseLost(f"job {lease.job_id}: lease renewal failed")
    with session_scope() as s:
        expires = s.scalar(select(Job.lease_expires_at).where(Job.id == lease.job_id, Job.lease_token == lease.token))
    if expires is None or _aware(expires) - _now() < EARLY_STOP:
        raise LeaseLost(f"job {lease.job_id}: lease lost or about to expire")


def _end_attempt(s, job_id: int, token: str, outcome: str, error: str | None = None) -> None:
    s.execute(update(JobAttempt).where(JobAttempt.job_id == job_id, JobAttempt.lease_token == token,
                                       JobAttempt.outcome == "running")
              .values(outcome=outcome, error=error, finished_at=_now()))


@dataclass(frozen=True)
class JobContext:
    job_id: int
    kind: str
    run_id: int | None
    params: dict[str, Any]
    llm: Any = None  # an LLMService override, in-process only (tests); None means the default


Handler = Callable[[JobContext], None]
_handlers: dict[str, Handler] = {}
_llm_overrides: dict[int, Any] = {}
_periodic: dict[str, tuple[float, Callable[[], None]]] = {}
_periodic_last: dict[str, float] = {}


def every(seconds: float, name: str) -> Callable[[Callable[[], None]], Callable[[], None]]:
    """Register a check the poller runs every ``seconds`` (e.g. "queue indexing if needed").
    Keep it quick: anything slow should enqueue a job instead of doing the work itself."""

    def register(fn: Callable[[], None]) -> Callable[[], None]:
        _periodic[name] = (seconds, fn)
        return fn

    return register


def handler(kind: str) -> Callable[[Handler], Handler]:
    """Register the function that runs jobs of ``kind``."""

    def register(fn: Handler) -> Handler:
        _handlers[kind] = fn
        return fn

    return register


def _load_handlers() -> None:
    """Import every module in the ``agents`` package, so every agent and handler is registered
    (a job queued before a restart may need one nothing has imported yet)."""
    import importlib
    import pkgutil

    import agents

    for info in pkgutil.iter_modules(agents.__path__):
        importlib.import_module(f"agents.{info.name}")


def _now() -> datetime:
    return datetime.now(timezone.utc)


def _aware(value: datetime | None) -> datetime | None:
    return value.replace(tzinfo=timezone.utc) if value is not None and value.tzinfo is None else value


# --- Enqueueing -------------------------------------------------------------------------------


def _actor_snapshot(actor: Actor) -> dict:
    return {"user_id": actor.user_id, "email": actor.email, "display_name": actor.display_name, "role": actor.role}


def enqueue(kind: str, *, params: dict[str, Any], run_id: int | None = None, actor: Actor | None = None,
            dedupe_key: str | None = None, run_after: datetime | None = None, max_attempts: int = 2,
            llm: Any = None, start_now: bool = True) -> int:
    """Store a job and, if this process has a free slot, start it at once. Returns its id.

    With ``dedupe_key``, a second enqueue with the same key returns the first job instead.
    ``llm`` is an in-process override (tests); after a restart the default model is used.
    """
    actor = actor or current_actor()
    if actor is None:
        raise user_error("A job needs a person to act as.")
    job = Job(kind=kind, params=params, run_id=run_id, actor=_actor_snapshot(actor), dedupe_key=dedupe_key,
              run_after=run_after or _now(), max_attempts=max_attempts)
    try:
        with session_scope() as s:
            s.add(job)
            s.flush()
            job_id = job.id
    except IntegrityError:
        if dedupe_key is None:
            raise
        with session_scope() as s:
            return s.scalar(select(Job.id).where(Job.dedupe_key == dedupe_key))
    if llm is not None:
        _llm_overrides[job_id] = llm
    if start_now:
        dispatcher().try_start(job_id)
    return job_id


@dataclass(frozen=True)
class JobView:
    id: int
    kind: str
    status: str
    run_id: int | None
    attempts: int
    error: str | None
    created_at: datetime
    started_at: datetime | None
    finished_at: datetime | None


def get_job(job_id: int) -> JobView | None:
    with session_scope() as s:
        j = s.get(Job, job_id)
        return None if j is None else JobView(j.id, j.kind, j.status, j.run_id, j.attempts, j.error, j.created_at,
                                              j.started_at, j.finished_at)


def job_for_key(dedupe_key: str) -> JobView | None:
    with session_scope() as s:
        job_id = s.scalar(select(Job.id).where(Job.dedupe_key == dedupe_key))
    return get_job(job_id) if job_id is not None else None


# --- The dispatcher ---------------------------------------------------------------------------


class Dispatcher:
    """Runs jobs in this process: at most ``concurrency`` at a time, each on its own thread."""

    def __init__(self, concurrency: int | None = None) -> None:
        self.token = f"{socket.gethostname()[:30]}-{os.getpid()}-{uuid.uuid4().hex[:6]}"
        self.concurrency = concurrency or get_settings().worker_concurrency
        self._active: dict[int, threading.Thread] = {}
        self._leases: dict[int, str] = {}   # job id → this worker's lease token
        self._lost: set[int] = set()        # jobs whose lease renewal failed
        self._lock = threading.Lock()
        self._poller: threading.Thread | None = None
        self._stop = threading.Event()
        self._last_heartbeat = 0.0

    # Claiming and running

    def try_start(self, job_id: int) -> bool:
        with self._lock:
            if len(self._active) >= self.concurrency or job_id in self._active:
                return False
            token = self._claim(job_id)
            if token is None:
                return False
            self._leases[job_id] = token
            with session_scope() as s:
                run_id = s.scalar(select(Job.run_id).where(Job.id == job_id))
            thread = threading.Thread(target=self._run, args=(job_id,), daemon=True,
                                      name=f"agent-run-{run_id}" if run_id else f"job-{job_id}")
            self._active[job_id] = thread
        thread.start()
        return True

    def _claim(self, job_id: int) -> str | None:
        """Take a queued job: a conditional update, so only one worker wins. Returns the new
        lease token, or None if someone else took it (or it isn't due)."""
        now, token = _now(), uuid.uuid4().hex
        with session_scope() as s:
            result = s.execute(update(Job).where(Job.id == job_id, Job.status == JobStatus.QUEUED.value,
                                                 Job.run_after <= now)
                               .values(status=JobStatus.RUNNING.value, locked_by=self.token, started_at=now,
                                       heartbeat_at=now, attempts=Job.attempts + 1, error=None,
                                       lease_token=token, lease_expires_at=now + LEASE))
            if result.rowcount != 1:
                return None
            attempt = s.scalar(select(Job.attempts).where(Job.id == job_id))
            s.add(JobAttempt(job_id=job_id, attempt=attempt, lease_token=token, worker=self.token, started_at=now))
        return token

    def _run(self, job_id: int) -> None:
        with self._lock:
            token = self._leases[job_id]
        lease_ctx = _current_lease.set(_Lease(job_id, token))
        try:
            with session_scope() as s:
                job = s.get(Job, job_id)
                kind, run_id, params, snapshot = job.kind, job.run_id, dict(job.params or {}), dict(job.actor or {})
            fn = _handlers.get(kind)
            if fn is None:
                _load_handlers()
                fn = _handlers.get(kind)
            if fn is None:
                raise user_error(f"No handler for job kind {kind!r}.")
            actor = _resolve_actor(snapshot)
            with acting_as(actor):
                fn(JobContext(job_id, kind, run_id, params, _llm_overrides.get(job_id)))
            self._finish(job_id, token, JobStatus.SUCCEEDED)
        except LeaseLost:
            self._lease_lost(job_id, token)
        except Exception as exc:  # a handler's failure is recorded, never left "running"
            safe = isinstance(exc, ResearchRoomError) and getattr(exc, "user_message", None)
            if not safe:
                log.exception("job %s crashed", job_id)
            self._finish(job_id, token, JobStatus.FAILED, safe or None)
        finally:
            _current_lease.reset(lease_ctx)
            _llm_overrides.pop(job_id, None)
            with self._lock:
                self._active.pop(job_id, None)
                self._leases.pop(job_id, None)
                self._lost.discard(job_id)
            self._start_waiting()  # keep the queue moving even without the poller

    def _finish(self, job_id: int, token: str, status: JobStatus, error: str | None = None) -> None:
        """Record how the job ended, only while this worker still holds its lease (fenced)."""
        try:
            with fenced_session(job_id, token) as s:
                job = s.get(Job, job_id)
                job.status, job.finished_at, job.locked_by = status.value, _now(), None
                job.lease_token = job.lease_expires_at = None
                job.error = (error or "The job hit an internal error.") if status == JobStatus.FAILED else None
                _end_attempt(s, job_id, token, status.value, job.error)
                if status == JobStatus.FAILED and job.run_id is not None:  # a run's own failures are recorded by the run
                    fail_run_in(s, job.run_id, error or "The agent could not start.")
        except LeaseLost:
            self._lease_lost(job_id, token)

    def _lease_lost(self, job_id: int, token: str) -> None:
        """The lease went to recovery or another worker: write nothing to the job or its run.
        Only this attempt's own history row is closed."""
        log.warning("job %s: lease lost; stopped without writing its result", job_id)
        with session_scope() as s:
            _end_attempt(s, job_id, token, "lost", "The worker lost its lease and stopped.")

    def _start_waiting(self) -> int:
        """Claim queued jobs that are due, up to the free slots. Returns how many started."""
        started = 0
        while True:
            with self._lock:
                free = self.concurrency - len(self._active)
            if free <= 0:
                return started
            with session_scope() as s:
                ids = list(s.scalars(select(Job.id).where(Job.status == JobStatus.QUEUED.value,
                                                          Job.run_after <= _now())
                                     .order_by(Job.run_after, Job.id).limit(free)))
            if not ids:
                return started
            progressed = False
            for job_id in ids:
                if self.try_start(job_id):
                    started += 1
                    progressed = True
            if not progressed:  # another process took them
                return started

    # Heartbeats and recovery

    def heartbeat(self) -> None:
        """Renew the lease of every job this worker runs. A lease that can't be renewed (taken
        or already expired) is lost: the job stops at its next check."""
        with self._lock:
            leases = dict(self._leases)
        for job_id, token in leases.items():
            now = _now()
            with session_scope() as s:
                renewed = s.execute(update(Job).where(Job.id == job_id, Job.lease_token == token,
                                                      Job.lease_expires_at > now)
                                    .values(heartbeat_at=now, lease_expires_at=now + LEASE)).rowcount
            if renewed != 1:
                with self._lock:
                    self._lost.add(job_id)
                log.warning("job %s: lease could not be renewed; it will stop", job_id)

    def recover_orphans(self, now: datetime | None = None) -> int:
        """Running jobs whose lease expired were cut off: queue again if their agent never
        started, otherwise fail them (and their run) with a plain message.

        Each job is locked and re-checked before it changes (``FOR UPDATE`` on PostgreSQL), so
        recovery waits for a fenced transaction in progress and skips a lease renewed meanwhile.
        A job claimed by an older process (no lease yet) is judged by its heartbeat."""
        now = now or _now()
        expired = and_(Job.status == JobStatus.RUNNING.value,
                       or_(Job.lease_expires_at < now,
                           and_(Job.lease_expires_at.is_(None), Job.heartbeat_at < now - ORPHAN_AFTER)))
        with session_scope() as s:
            ids = list(s.scalars(select(Job.id).where(expired)))
        recovered = 0
        for job_id in ids:
            with session_scope() as s:
                job = s.execute(select(Job).where(Job.id == job_id, expired).with_for_update()).scalar_one_or_none()
                if job is None:  # renewed or finished while we waited
                    continue
                if job.lease_token:
                    _end_attempt(s, job.id, job.lease_token, "cut_off", "Its lease expired.")
                run = s.get(AgentRun, job.run_id) if job.run_id else None
                never_started = run is None or run.status == AgentRunStatus.QUEUED.value
                job.locked_by, job.lease_token, job.lease_expires_at = None, None, None
                if never_started and job.attempts < job.max_attempts:
                    job.status, job.heartbeat_at = JobStatus.QUEUED.value, None
                    log.warning("job %s was cut off before starting; queued again", job.id)
                else:
                    job.status, job.finished_at, job.error = JobStatus.FAILED.value, _now(), CUT_OFF_MESSAGE
                    log.warning("job %s was cut off part-way; marked failed", job.id)
                    if job.run_id:
                        fail_run_in(s, job.run_id, CUT_OFF_MESSAGE)
            recovered += 1
        return recovered

    def poll_once(self) -> int:
        if time.monotonic() - self._last_heartbeat >= HEARTBEAT_SECONDS:
            self._last_heartbeat = time.monotonic()
            self.heartbeat()
        self.recover_orphans()
        self.run_periodic()
        return self._start_waiting()

    def run_periodic(self) -> None:
        now = time.monotonic()
        for name, (seconds, fn) in list(_periodic.items()):
            if now - _periodic_last.get(name, -1e9) < seconds:
                continue
            _periodic_last[name] = now
            try:
                fn()
            except Exception:  # one failing check must not stop the others or the poller
                log.exception("periodic check %s failed", name)

    def start_poller(self) -> None:
        """Start the background poller (once per process). Called at API start-up."""
        if self._poller is not None and self._poller.is_alive():
            return
        _load_handlers()
        self._stop.clear()

        def loop() -> None:
            log.info("job worker %s started (concurrency %s)", self.token, self.concurrency)
            while not self._stop.is_set():
                try:
                    self.poll_once()
                except Exception:  # a database blip must not kill the poller
                    log.exception("job poller iteration failed")
                self._stop.wait(POLL_SECONDS)

        self._poller = threading.Thread(target=loop, name="job-poller", daemon=True)
        self._poller.start()

    def stop_poller(self) -> None:
        self._stop.set()

    def drain(self, timeout: float = 15.0) -> None:
        """Run until nothing is running or due (tests, scripts). Joins the job threads."""
        deadline = time.monotonic() + timeout
        while time.monotonic() < deadline:
            self._start_waiting()
            with self._lock:
                threads = list(self._active.values())
            if not threads:
                return
            for t in threads:
                t.join(timeout=max(0.0, deadline - time.monotonic()))


_dispatcher: Dispatcher | None = None
_dispatcher_lock = threading.Lock()


def dispatcher() -> Dispatcher:
    global _dispatcher
    with _dispatcher_lock:
        if _dispatcher is None:
            _dispatcher = Dispatcher()
        return _dispatcher


def reset_dispatcher() -> None:
    """Forget this process's dispatcher (tests)."""
    global _dispatcher
    with _dispatcher_lock:
        if _dispatcher is not None:
            _dispatcher.stop_poller()
        _dispatcher = None
    _llm_overrides.clear()
    _periodic_last.clear()


# --- Helpers -----------------------------------------------------------------------------------


def system_actor() -> Actor | None:
    """The account housekeeping jobs act as (e.g. indexing): the earliest active owner."""
    from core.enums import MemberRole

    with session_scope() as s:
        user = s.scalars(select(User).where(User.role == MemberRole.OWNER.value, User.is_active.is_(True))
                         .order_by(User.created_at, User.id)).first()
        return None if user is None else Actor(user.id, user.email, user.display_name, user.role)


def _resolve_actor(snapshot: dict) -> Actor:
    """Who a job acts as, with their *current* role. Deactivated people's jobs don't run."""
    user_id = snapshot.get("user_id")
    if user_id is None:  # local development owner (AUTH_MODE=local)
        return Actor(None, snapshot.get("email", ""), snapshot.get("display_name", ""), snapshot.get("role", ""))
    with session_scope() as s:
        user = s.get(User, user_id)
        if user is None or not user.is_active:
            raise user_error("The person who started this no longer has access.")
        return Actor(user.id, user.email, user.display_name, user.role)


class _Message(ResearchRoomError):
    @property
    def user_message(self) -> str:  # type: ignore[override]
        return str(self)


def fail_run(run_id: int, message: str) -> None:
    """Mark an agent run failed (if it hasn't ended) and note why on its timeline."""
    with session_scope() as s:
        fail_run_in(s, run_id, message)


def fail_run_in(s, run_id: int, message: str) -> None:
    """``fail_run`` inside the caller's (usually fenced) transaction."""
    from sqlalchemy import func

    run = s.get(AgentRun, run_id)
    if run is None or run.status not in (AgentRunStatus.QUEUED.value, AgentRunStatus.RUNNING.value,
                                         AgentRunStatus.STOP_REQUESTED.value):
        return
    seq = (s.scalar(select(func.max(AgentStep.seq)).where(AgentStep.run_id == run_id)) or 0) + 1
    s.add(AgentStep(run_id=run_id, seq=seq, kind=AgentStepKind.ERROR.value, data={"message": message}))
    run.status, run.error, run.finished_at = AgentRunStatus.FAILED.value, message, _now()


def user_error(message: str) -> ResearchRoomError:
    """An error whose message is safe to show (for handlers)."""
    return _Message(message)
