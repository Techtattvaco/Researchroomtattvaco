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
"""

from __future__ import annotations

import os
import socket
import threading
import time
import uuid
from collections.abc import Callable
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone
from typing import Any

from sqlalchemy import select, update
from sqlalchemy.exc import IntegrityError

from config import get_settings
from core.access import Actor, acting_as, current_actor
from core.database import session_scope
from core.enums import AgentRunStatus, AgentStepKind, JobStatus
from core.exceptions import ResearchRoomError
from core.logging_config import get_logger
from core.models import AgentRun, AgentStep, Job, User

log = get_logger("jobs")

HEARTBEAT_SECONDS = 15
ORPHAN_AFTER = timedelta(seconds=75)  # five missed heartbeats
POLL_SECONDS = 5.0
CUT_OFF_MESSAGE = "Cut off by a server restart before it finished. Start it again."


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
        self._lock = threading.Lock()
        self._poller: threading.Thread | None = None
        self._stop = threading.Event()
        self._last_heartbeat = 0.0

    # Claiming and running

    def try_start(self, job_id: int) -> bool:
        with self._lock:
            if len(self._active) >= self.concurrency or job_id in self._active:
                return False
            if not self._claim(job_id):
                return False
            with session_scope() as s:
                run_id = s.scalar(select(Job.run_id).where(Job.id == job_id))
            thread = threading.Thread(target=self._run, args=(job_id,), daemon=True,
                                      name=f"agent-run-{run_id}" if run_id else f"job-{job_id}")
            self._active[job_id] = thread
        thread.start()
        return True

    def _claim(self, job_id: int) -> bool:
        now = _now()
        with session_scope() as s:
            result = s.execute(update(Job).where(Job.id == job_id, Job.status == JobStatus.QUEUED.value,
                                                 Job.run_after <= now)
                               .values(status=JobStatus.RUNNING.value, locked_by=self.token, started_at=now,
                                       heartbeat_at=now, attempts=Job.attempts + 1, error=None))
            return result.rowcount == 1

    def _run(self, job_id: int) -> None:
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
            self._finish(job_id, JobStatus.SUCCEEDED)
        except Exception as exc:  # a handler's failure is recorded, never left "running"
            safe = isinstance(exc, ResearchRoomError) and getattr(exc, "user_message", None)
            if not safe:
                log.exception("job %s crashed", job_id)
            self._finish(job_id, JobStatus.FAILED, safe or None)
        finally:
            _llm_overrides.pop(job_id, None)
            with self._lock:
                self._active.pop(job_id, None)
            self._start_waiting()  # keep the queue moving even without the poller

    def _finish(self, job_id: int, status: JobStatus, error: str | None = None) -> None:
        with session_scope() as s:
            job = s.get(Job, job_id)
            job.status, job.finished_at, job.locked_by = status.value, _now(), None
            job.error = (error or "The job hit an internal error.") if status == JobStatus.FAILED else None
            run_id = job.run_id
        if status == JobStatus.FAILED and run_id is not None:  # a run's own failures are recorded by the run
            fail_run(run_id, error or "The agent could not start.")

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
        with self._lock:
            ids = list(self._active)
        if ids:
            with session_scope() as s:
                s.execute(update(Job).where(Job.id.in_(ids), Job.locked_by == self.token)
                          .values(heartbeat_at=_now()))

    def recover_orphans(self) -> int:
        """Running jobs whose heartbeat stopped were cut off: queue again if their agent never
        started, otherwise fail them (and their run) with a plain message."""
        cutoff = _now() - ORPHAN_AFTER
        with self._lock:
            mine = set(self._active)
        recovered = 0
        with session_scope() as s:
            stale = list(s.scalars(select(Job).where(Job.status == JobStatus.RUNNING.value,
                                                     Job.heartbeat_at < cutoff)))
            for job in stale:
                if job.id in mine:
                    continue
                run = s.get(AgentRun, job.run_id) if job.run_id else None
                never_started = run is None or run.status == AgentRunStatus.QUEUED.value
                if never_started and job.attempts < job.max_attempts:
                    job.status, job.locked_by, job.heartbeat_at = JobStatus.QUEUED.value, None, None
                    log.warning("job %s was cut off before starting; queued again", job.id)
                else:
                    job.status, job.locked_by, job.finished_at = JobStatus.FAILED.value, None, _now()
                    job.error = CUT_OFF_MESSAGE
                    log.warning("job %s was cut off part-way; marked failed", job.id)
                recovered += 1
            failed_runs = [j.run_id for j in stale if j.status == JobStatus.FAILED.value and j.run_id]
        for run_id in failed_runs:
            fail_run(run_id, CUT_OFF_MESSAGE)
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
    from sqlalchemy import func

    with session_scope() as s:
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
