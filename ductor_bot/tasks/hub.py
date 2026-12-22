"""TaskHub: central coordinator for background task delegation."""

from __future__ import annotations

import asyncio
import contextlib
import logging
import time
import traceback
from collections.abc import Awaitable, Callable
from typing import TYPE_CHECKING, Literal

from ductor_bot.cli._log_redact import redact_error_text
from ductor_bot.cli.types import AgentRequest, AgentResponse
from ductor_bot.tasks.models import (
    TaskDiagnostics,
    TaskEntry,
    TaskInFlight,
    TaskResult,
    TaskSubmit,
    normalise_priority,
)
from ductor_bot.workspace.anchor import anchor_workspace_paths
from ductor_bot.workspace.loader import build_appended_files_block

if TYPE_CHECKING:
    from pathlib import Path

    from ductor_bot.cli.process_registry import ProcessRegistry
    from ductor_bot.cli.service import CLIService
    from ductor_bot.config import TasksConfig
    from ductor_bot.tasks.registry import TaskRegistry
    from ductor_bot.workspace.paths import DuctorPaths

logger = logging.getLogger(__name__)

_FINISHED = frozenset({"done", "failed", "cancelled"})
_RESUMABLE = frozenset({"done", "failed", "cancelled", "waiting"})
_MAINTENANCE_INTERVAL = 5 * 3600  # 5 hours

TaskResultCallback = Callable[[TaskResult], Awaitable[None]]
QuestionHandler = Callable[[str, str, str, int, int | None], Awaitable[None]]
# QuestionHandler(task_id, question, prompt_preview, chat_id, thread_id) -> None

TASK_PROMPT_SUFFIX = """

---
TASK RULES (MANDATORY):
You are a background task agent. You have NO direct user access.

IMPORTANT — If you need ANY information to complete this task (missing details,
clarifications, preferences), you MUST use this tool:
```
python3 tools/task_tools/ask_parent.py "your question here"
```
Do NOT include questions in your response text. The tool forwards your question
to the parent agent who will resume you with the answer.

After finishing, update your task memory: {taskmemory_path}
"""

_RESUME_REMINDER = """

---
REMINDER: You are a background task agent with NO direct user access.
- Need more info? Use: python3 tools/task_tools/ask_parent.py "question"
- Do NOT put questions in your response — the user cannot see them.
- When done, write your final results to: {taskmemory_path}
"""


class TaskHub:
    """Central coordinator for background task delegation.

    Combines ``BackgroundObserver`` execution pattern with ``InterAgentBus``
    result-delivery pattern. Manages the full lifecycle: submit → execute →
    question handling → result delivery.
    """

    def __init__(  # noqa: PLR0913
        self,
        registry: TaskRegistry,
        paths: DuctorPaths,
        *,
        cli_service: CLIService | None = None,
        config: TasksConfig,
        append_system_prompt_files: list[str] | None = None,
        process_registry: ProcessRegistry | None = None,
    ) -> None:
        self._registry = registry
        self._paths = paths
        self._cli_service = cli_service
        self._cli_services: dict[str, CLIService] = {}
        self._agent_tasks_dirs: dict[str, Path] = {}
        self._agent_paths: dict[str, DuctorPaths] = {}
        self._append_system_prompt_files = append_system_prompt_files or []
        self._config = config
        self._in_flight: dict[str, TaskInFlight] = {}
        self._result_handlers: dict[str, TaskResultCallback] = {}
        self._question_handlers: dict[str, QuestionHandler] = {}
        self._agent_chat_ids: dict[str, int] = {}
        self._maintenance_task: asyncio.Task[None] | None = None
        # #92: registry used to kill task subprocess trees on cancel. A single
        # shared registry works when all task subprocesses register into it
        # (supervisor wires this — see ``AgentSupervisor._wire_task_hub``).
        # For multi-agent setups where each agent owns its own ProcessRegistry,
        # per-agent lookups take precedence via ``_agent_process_registries``.
        self._process_registry = process_registry
        self._agent_process_registries: dict[str, ProcessRegistry] = {}
        self._pending_deliveries: set[asyncio.Task[None]] = set()

    def start_maintenance(self) -> None:
        """Start periodic orphan cleanup (call once after bot startup)."""
        if self._maintenance_task is None:
            self._maintenance_task = asyncio.create_task(
                self._maintenance_loop(), name="task-maintenance"
            )

    @property
    def registry(self) -> TaskRegistry:
        return self._registry

    def set_result_handler(self, agent_name: str, handler: TaskResultCallback) -> None:
        """Register callback for delivering results to a parent agent."""
        self._result_handlers[agent_name] = handler

    def set_question_handler(self, agent_name: str, handler: QuestionHandler) -> None:
        """Register handler for task-agent questions (ask_parent)."""
        self._question_handlers[agent_name] = handler

    def set_cli_service(self, agent_name: str, cli: CLIService) -> None:
        """Register a per-agent CLI service for task execution."""
        self._cli_services[agent_name] = cli

    def set_agent_process_registry(
        self, agent_name: str, process_registry: ProcessRegistry
    ) -> None:
        """Register a per-agent ProcessRegistry for subprocess-aware cancel.

        Each agent's orchestrator owns its own ``ProcessRegistry`` (see
        ``Orchestrator.__init__``), and task subprocesses register under the
        label ``task:<id>`` in THAT registry. When cancel() fires for a task
        we therefore need the registry tied to the task's parent agent; this
        map provides that lookup. Falls back to the shared ``_process_registry``
        when no per-agent entry exists.
        """
        self._agent_process_registries[agent_name] = process_registry

    def _resolve_process_registry(self, parent_agent: str | None) -> ProcessRegistry | None:
        """Pick the ProcessRegistry for *parent_agent*, or the shared default."""
        if parent_agent and parent_agent in self._agent_process_registries:
            return self._agent_process_registries[parent_agent]
        return self._process_registry

    def set_agent_paths(self, agent_name: str, paths: DuctorPaths) -> None:
        """Register per-agent paths for task folder isolation."""
        self._agent_tasks_dirs[agent_name] = paths.tasks_dir
        self._agent_paths[agent_name] = paths

    def set_agent_chat_id(self, agent_name: str, chat_id: int) -> None:
        """Register the primary chat_id for an agent (for resolving CLI-submitted tasks)."""
        self._agent_chat_ids[agent_name] = chat_id

    def _check_enabled(self) -> None:
        if not self._config.enabled:
            msg = "Task system is disabled"
            raise ValueError(msg)
        if self._cli_service is None and not self._cli_services:
            msg = "CLIService not available"
            raise ValueError(msg)

    def submit(self, submit: TaskSubmit) -> str:
        """Create a task, spawn CLI subprocess. Returns task_id."""
        self._check_enabled()

        # Resolve chat_id: CLI subprocess doesn't know it, look up from agent name
        if not submit.chat_id:
            resolved = self._agent_chat_ids.get(submit.parent_agent, 0)
            if resolved:
                submit.chat_id = resolved

        # #79: interactive tasks bypass the per-chat concurrency cap so
        # direct user follow-ups stay responsive under heavy batch load.
        # Active count excludes already-running interactive tasks for the
        # same reason — they never "fill up" the cap for background work.
        priority = normalise_priority(submit.priority)
        if priority != "interactive":
            active = sum(
                1
                for t in self._in_flight.values()
                if t.entry.chat_id == submit.chat_id
                and t.asyncio_task
                and not t.asyncio_task.done()
                and t.entry.priority != "interactive"
            )
            if active >= self._config.max_parallel:
                msg = f"Too many background tasks ({self._config.max_parallel} max)"
                raise ValueError(msg)

        provider = submit.provider_override or ""
        model = submit.model_override or ""
        thinking = submit.thinking_override or ""
        reasoning_effort = submit.reasoning_effort_override or ""

        # Resolve per-agent tasks_dir for folder isolation
        agent_tasks_dir = self._agent_tasks_dirs.get(submit.parent_agent)
        entry = self._registry.create(
            submit,
            provider,
            model,
            thinking=thinking,
            reasoning_effort=reasoning_effort,
            tasks_dir=agent_tasks_dir,
            priority=priority,
        )

        # Build prompt with mandatory suffix
        full_prompt = submit.prompt + self._instructions(entry, TASK_PROMPT_SUFFIX)

        self._spawn(entry, full_prompt, thinking)

        logger.info(
            "Task submitted id=%s name='%s' parent=%s provider=%s",
            entry.task_id,
            entry.name,
            submit.parent_agent,
            entry.provider or "(parent default)",
        )
        return entry.task_id

    def resume(self, task_id: str, follow_up: str, *, parent_agent: str = "") -> str:
        """Resume a completed task's CLI session with a follow-up. Returns task_id."""
        self._check_enabled()

        entry = self._registry.get(task_id)
        if entry is None:
            msg = f"Task '{task_id}' not found"
            raise ValueError(msg)
        if entry.status not in _RESUMABLE:
            msg = f"Task '{task_id}' is still {entry.status}"
            raise ValueError(msg)
        if not entry.session_id:
            msg = f"Task '{task_id}' has no resumable session"
            raise ValueError(msg)
        if not entry.provider:
            msg = f"Task '{task_id}' has no provider recorded"
            raise ValueError(msg)

        # #158: the persisted status can lag behind the actual execution
        # (e.g. a stale "waiting"/"done" while the subprocess still runs).
        # Never spawn a second run for the same task_id — _spawn() would
        # overwrite the in-flight handle and the two runs would race on
        # status updates and result delivery.
        inflight = self._in_flight.get(task_id)
        if inflight and inflight.asyncio_task and not inflight.asyncio_task.done():
            msg = f"Task '{task_id}' is already running"
            raise ValueError(msg)

        # Reset to running — same entry, same folder, same task_id
        self._registry.update_status(
            task_id,
            "running",
            completed_at=0.0,
            error="",
            result_preview="",
            diagnostics=None,
            last_question="",
        )

        # Append a short system reminder so the task agent remembers how to
        # communicate (ask_parent, TASKMEMORY, no direct user access).
        full_prompt = follow_up + self._instructions(entry, _RESUME_REMINDER)
        self._spawn(entry, full_prompt, entry.thinking, resume_session=entry.session_id)

        logger.info(
            "Task resumed id=%s name='%s' provider=%s",
            task_id,
            entry.name,
            entry.provider,
        )
        return task_id

    def _spawn(
        self,
        entry: TaskEntry,
        prompt: str,
        thinking: str,
        *,
        resume_session: str | None = None,
    ) -> None:
        """Create the asyncio task and register it in-flight."""
        inflight = TaskInFlight(entry=entry)
        atask = asyncio.create_task(
            self._run(entry, prompt, thinking, resume_session=resume_session),
            name=f"task:{entry.task_id}",
        )
        inflight.asyncio_task = atask
        atask.add_done_callback(lambda _: self._in_flight.pop(entry.task_id, None))
        self._in_flight[entry.task_id] = inflight

    async def forward_question(self, task_id: str, question: str) -> str:
        """Forward a task agent's question to the parent. Returns immediately.

        The question is delivered asynchronously to the parent agent's Telegram
        chat. The parent answers by resuming the task with ``resume_task.py``.
        """
        entry = self._registry.get(task_id)
        if entry is None:
            return "Error: Task not found"

        handler = self._question_handlers.get(entry.parent_agent)
        if handler is None:
            return f"Error: No question handler for agent '{entry.parent_agent}'"

        logger.info(
            "Task %s forwarding question to '%s': %s",
            task_id,
            entry.parent_agent,
            question[:80],
        )

        self._registry.update_status(
            task_id,
            entry.status,
            question_count=entry.question_count + 1,
            last_question=question[:200],
        )

        # Mark in-flight task so _run() uses "waiting" instead of "done"
        inflight = self._in_flight.get(task_id)
        if inflight:
            inflight.has_pending_question = True

        # Fire-and-forget: deliver to parent's Telegram chat
        task = asyncio.create_task(
            self._deliver_question(handler, entry, question),
            name=f"task-question:{task_id}",
        )
        task.add_done_callback(lambda _: None)  # prevent GC of fire-and-forget task

        return (
            "Question forwarded to parent agent. "
            "Finish your current work — you will be resumed with the answer."
        )

    async def _deliver_question(
        self,
        handler: QuestionHandler,
        entry: TaskEntry,
        question: str,
    ) -> None:
        """Deliver question to parent agent (background coroutine)."""
        try:
            await handler(
                entry.task_id,
                question,
                entry.prompt_preview,
                entry.chat_id,
                entry.thread_id,
            )
        except Exception:
            logger.exception("Question delivery failed for task %s", entry.task_id)

    def _cancel_waiting(self, task_id: str) -> bool:
        """A waiting worker has already exited. Keep its session available for resume."""
        entry = self._registry.get(task_id)
        if entry is None or entry.status != "waiting":
            return False
        self._registry.update_status(
            task_id,
            "cancelled",
            last_question="",
            completed_at=time.time(),
            diagnostics=TaskDiagnostics(stage="cancelled", cancelled=True),
        )
        logger.info("Cancelled waiting task id=%s", task_id)
        return True

    async def cancel(self, task_id: str) -> bool:
        """Cancel a running or waiting task. Returns True if cancelled.

        Kill order (per issue #92 / Pitfall 2): subprocess tree first so the
        CLI's streaming ``await`` unblocks, THEN asyncio task. Inverting this
        order hangs — ``cli.execute`` is blocked on the subprocess pipe, and
        a pending ``CancelledError`` cannot propagate until the pipe closes.
        """
        inflight = self._in_flight.get(task_id)
        if inflight is None or inflight.asyncio_task is None or inflight.asyncio_task.done():
            if self._cancel_waiting(task_id):
                return True
            logger.info("Cancel requested for non-running task id=%s", task_id)
            return False
        registry = self._resolve_process_registry(inflight.entry.parent_agent)
        if registry is not None:
            await registry.kill_for_task(task_id)
        inflight.asyncio_task.cancel()
        with contextlib.suppress(asyncio.CancelledError):
            await inflight.asyncio_task
        # A question may already be awaiting final delivery when cancel arrives.
        self._cancel_waiting(task_id)
        logger.info("Task cancel accepted id=%s name='%s'", task_id, inflight.entry.name)
        return True

    async def cancel_all(self, chat_id: int) -> int:
        """Cancel all running and waiting tasks for a chat.

        Kill order mirrors :meth:`cancel`: every task's subprocess tree is
        killed first (one ``kill_for_task`` per task) before any asyncio
        ``Task.cancel`` fires. Sequential ``await`` keeps each SIGTERM→SIGKILL
        ladder independent (see threat T-02-03).
        """
        targets: list[tuple[str, str | None, asyncio.Task[None]]] = [
            (inflight.entry.task_id, inflight.entry.parent_agent, inflight.asyncio_task)
            for inflight in list(self._in_flight.values())
            if (
                inflight.entry.chat_id == chat_id
                and inflight.asyncio_task
                and not inflight.asyncio_task.done()
            )
        ]
        running_ids = {task_id for task_id, _, _ in targets}
        waiting = sum(
            self._cancel_waiting(entry.task_id)
            for entry in self._registry.list_all(chat_id=chat_id)
            if entry.status == "waiting" and entry.task_id not in running_ids
        )
        if not targets:
            return waiting
        for task_id, parent_agent, _ in targets:
            registry = self._resolve_process_registry(parent_agent)
            if registry is not None:
                await registry.kill_for_task(task_id)
        cancelled: list[asyncio.Task[None]] = [atask for _, _, atask in targets]
        for atask in cancelled:
            atask.cancel()
        await asyncio.gather(*cancelled, return_exceptions=True)
        for task_id in running_ids:
            self._cancel_waiting(task_id)
        count = len(cancelled) + waiting
        logger.info("Task cancel accepted for %d task(s) chat=%s", count, chat_id)
        return count

    async def shutdown(self) -> None:
        """Cancel all in-flight tasks and clean up."""
        if self._maintenance_task and not self._maintenance_task.done():
            self._maintenance_task.cancel()
            with contextlib.suppress(asyncio.CancelledError):
                await self._maintenance_task
            self._maintenance_task = None

        cancelled: list[asyncio.Task[None]] = []
        for inflight in list(self._in_flight.values()):
            if inflight.asyncio_task and not inflight.asyncio_task.done():
                inflight.asyncio_task.cancel()
                cancelled.append(inflight.asyncio_task)
        if cancelled:
            await asyncio.gather(*cancelled, return_exceptions=True)
        self._in_flight.clear()
        if self._pending_deliveries:
            await asyncio.gather(*self._pending_deliveries, return_exceptions=True)

    async def _maintenance_loop(self) -> None:
        """Periodically clean orphaned task entries/folders and old finished tasks."""
        try:
            while True:
                try:
                    self._run_maintenance_once()
                except Exception:
                    logger.exception("Task maintenance failed (continuing)")
                await asyncio.sleep(_MAINTENANCE_INTERVAL)
        except asyncio.CancelledError:
            pass

    def _run_maintenance_once(self) -> None:
        """Run one task registry maintenance pass."""
        removed = self._registry.cleanup_orphans()
        if removed:
            logger.info("Task maintenance: removed %d orphan(s)", removed)
        pruned = self._registry.cleanup_finished_retention(
            max_age_hours=self._config.finished_retention_hours,
            keep_last=self._config.finished_keep_last,
        )
        if pruned:
            logger.info("Task maintenance: pruned %d finished task(s)", pruned)

    def _start_final_delivery(self, result: TaskResult) -> asyncio.Task[None]:
        delivery_task = asyncio.create_task(self._deliver(result))
        self._pending_deliveries.add(delivery_task)
        delivery_task.add_done_callback(self._pending_deliveries.discard)
        return delivery_task

    def _instructions(self, entry: TaskEntry, template: str) -> str:
        cli = self._cli_services.get(entry.parent_agent) or self._cli_service
        paths = self._agent_paths.get(entry.parent_agent, self._paths)
        workspace = paths.workspace if cli and not cli.docker_enabled else None
        text = template.format(taskmemory_path=self._registry.taskmemory_path(entry.task_id))
        return anchor_workspace_paths(text, workspace)

    async def _prepare_request(
        self,
        entry: TaskEntry,
        prompt: str,
        cli: CLIService,
        resume_session: str | None,
    ) -> AgentRequest:
        """Build the CLI request for a task run and pre-resolve provider/model."""
        agent_paths = self._agent_paths.get(entry.parent_agent, self._paths)
        files_block = await build_appended_files_block(
            agent_paths, self._append_system_prompt_files
        )

        request = AgentRequest(
            prompt=prompt,
            append_system_prompt=files_block,
            model_override=entry.model or None,
            provider_override=entry.provider or None,
            effort_override=entry.reasoning_effort or None,
            chat_id=entry.chat_id,
            topic_id=entry.thread_id,
            process_label=f"task:{entry.task_id}",
            timeout_seconds=self._config.timeout_seconds,
            resume_session=resume_session,
        )

        # Pre-resolve effective provider/model so the entry is never empty
        eff_provider, eff_model = cli.resolve_provider(request)
        if eff_provider and not entry.provider:
            self._registry.update_status(
                entry.task_id, "running", provider=eff_provider, model=eff_model
            )
            entry.provider = eff_provider
            entry.model = eff_model
        return request

    async def _run(
        self,
        entry: TaskEntry,
        prompt: str,
        thinking: str,
        *,
        resume_session: str | None = None,
    ) -> None:
        """Execute task as CLI subprocess."""
        cli = self._cli_services.get(entry.parent_agent) or self._cli_service
        t0 = time.monotonic()
        final_delivery_started = False
        stage: Literal["setup", "execution", "delivery"] = "setup"
        try:
            cli = _require_cli_service(cli)
            timeout = self._config.timeout_seconds
            request = await self._prepare_request(entry, prompt, cli, resume_session)
            stage = "execution"
            response = await cli.execute(request)
            stage = "delivery"

            elapsed = time.monotonic() - t0
            inflight = self._in_flight.get(entry.task_id)
            has_pending = bool(inflight and inflight.has_pending_question)
            status, error = _classify_task_response(response, timeout, has_pending)
            diagnostics = _task_diagnostics(response, status)
            result_text = response.result
            if status == "failed":
                result_text = _failed_progress(
                    response.partial_output, self._registry.taskmemory_path(entry.task_id)
                )
            elif status == "cancelled":
                result_text = redact_error_text(result_text, max_length=_TASKMEMORY_MAX_LEN)

            self._registry.update_status(
                entry.task_id,
                status,
                session_id=response.session_id or entry.session_id,
                diagnostics=diagnostics,
                completed_at=time.time(),
                elapsed_seconds=elapsed,
                error=error,
                result_preview=result_text[:_RESULT_PREVIEW_LEN],
                num_turns=entry.num_turns + response.num_turns,
            )

            session_id = entry.session_id

            # Append TASKMEMORY.md content so the parent gets the full picture.
            # Also include it on cancelled tasks (MED #1): partial work a
            # sub-agent wrote before SIGTERM/SIGKILL must not be silently lost.
            if status in {"done", "cancelled"}:
                taskmemory = self._registry.taskmemory_path(entry.task_id)
                result_text = _append_taskmemory(result_text, taskmemory)

            # Append resume hint so the parent agent knows it can follow up
            if status == "done" and session_id:
                result_text += (
                    f"\n\n---\nTo continue this task's conversation, use:\n"
                    f'python3 tools/task_tools/resume_task.py {entry.task_id} "your follow-up"'
                )

            final_delivery_started = True
            await asyncio.shield(
                self._start_final_delivery(
                    TaskResult(
                        task_id=entry.task_id,
                        chat_id=entry.chat_id,
                        parent_agent=entry.parent_agent,
                        name=entry.name,
                        prompt_preview=entry.prompt_preview,
                        result_text=result_text,
                        status=status,
                        elapsed_seconds=elapsed,
                        provider=entry.provider,
                        model=entry.model,
                        session_id=session_id,
                        error=error,
                        task_folder=str(self._registry.task_folder(entry.task_id)),
                        original_prompt=entry.original_prompt,
                        thread_id=entry.thread_id,
                    )
                )
            )

        except asyncio.CancelledError:
            if final_delivery_started:
                logger.info(
                    "Task %s cancelled after completion — finished result preserved",
                    entry.task_id,
                )
                raise
            elapsed = time.monotonic() - t0
            self._registry.update_status(
                entry.task_id,
                "cancelled",
                diagnostics=TaskDiagnostics(stage="cancelled", cancelled=True),
                completed_at=time.time(),
                elapsed_seconds=elapsed,
            )
            # MED #1: include any partial TASKMEMORY.md the sub-agent wrote
            # before cancellation so the parent sees the progress, not silence.
            taskmemory = self._registry.taskmemory_path(entry.task_id)
            partial_text = _append_taskmemory("", taskmemory)
            with contextlib.suppress(Exception):
                await self._deliver(
                    TaskResult(
                        task_id=entry.task_id,
                        chat_id=entry.chat_id,
                        parent_agent=entry.parent_agent,
                        name=entry.name,
                        prompt_preview=entry.prompt_preview,
                        result_text=partial_text,
                        status="cancelled",
                        elapsed_seconds=elapsed,
                        provider=entry.provider,
                        model=entry.model,
                        original_prompt=entry.original_prompt,
                        thread_id=entry.thread_id,
                    )
                )
            raise

        except Exception as exc:
            elapsed = time.monotonic() - t0
            # Never log raw exc_info. Providers can echo secrets in the exception.
            logger.log(
                logging.ERROR,
                "Task failed id=%s stage=%s cause=%s\n%s",
                entry.task_id,
                stage,
                type(exc).__name__,
                redact_error_text(traceback.format_exc(), max_length=8000),
            )
            error_msg = (
                "CLI unavailable. Check the provider installation."
                if cli is None or isinstance(exc, FileNotFoundError)
                else f"Task {stage} failed. Check the bot logs."
            )
            partial = _failed_progress("", self._registry.taskmemory_path(entry.task_id))
            self._registry.update_status(
                entry.task_id,
                "failed",
                completed_at=time.time(),
                elapsed_seconds=elapsed,
                error=error_msg,
                diagnostics=TaskDiagnostics(stage=stage),
                result_preview=partial[:_RESULT_PREVIEW_LEN],
            )
            await self._deliver(
                TaskResult(
                    task_id=entry.task_id,
                    chat_id=entry.chat_id,
                    parent_agent=entry.parent_agent,
                    name=entry.name,
                    prompt_preview=entry.prompt_preview,
                    result_text=partial,
                    status="failed",
                    elapsed_seconds=elapsed,
                    provider=entry.provider,
                    model=entry.model,
                    session_id=entry.session_id,
                    error=error_msg,
                    original_prompt=entry.original_prompt,
                    thread_id=entry.thread_id,
                )
            )

    async def _deliver(self, result: TaskResult) -> None:
        """Deliver result to the parent agent's registered callback."""
        handler = self._result_handlers.get(result.parent_agent)
        if handler is None:
            logger.warning(
                "No result handler for parent '%s' task=%s — result lost",
                result.parent_agent,
                result.task_id,
            )
            return
        try:
            await handler(result)
        except Exception:
            logger.exception(
                "Error delivering task result id=%s to '%s'",
                result.task_id,
                result.parent_agent,
            )


_RESULT_PREVIEW_LEN = 200
_TASKMEMORY_MAX_LEN = 4000
# Exit codes that map to user-initiated cancel (SIGTERM=15, SIGKILL=9).
# Subprocess module reports these as 128+signal (143/137) or negative signal (-15/-9).
_CANCEL_RETURNCODES = frozenset({143, 137, -15, -9})


def _classify_task_response(
    response: AgentResponse, timeout: float, has_pending_question: bool
) -> tuple[str, str]:
    """Map a CLIResponse to (status, error_message) for the task registry.

    Exit 143/137 (= 128 + SIGTERM/SIGKILL) means kill_for_task terminated the
    subprocess — surface as ``cancelled``, not ``failed``.
    """
    if response.timed_out:
        return "failed", f"Timeout after {timeout:.0f}s"
    if response.is_error:
        if response.returncode in _CANCEL_RETURNCODES:
            return "cancelled", ""
        detail = response.result if response.result != response.partial_output else ""
        reason = redact_error_text(detail or response.stderr)
        if not reason and response.returncode is not None:
            reason = f"Provider exited with code {response.returncode} without a final response."
        return "failed", reason or "CLI error"
    if has_pending_question:
        return "waiting", ""
    return "done", ""


def _require_cli_service(cli: CLIService | None) -> CLIService:
    if cli is None:
        raise RuntimeError("No CLI service available")
    return cli


def _task_diagnostics(response: AgentResponse, status: str) -> TaskDiagnostics | None:
    if status not in {"failed", "cancelled"}:
        return None
    cancelled = status == "cancelled"
    return TaskDiagnostics(
        stage="cancelled" if cancelled else "timeout" if response.timed_out else "provider",
        returncode=response.returncode,
        timed_out=response.timed_out,
        cancelled=cancelled,
        stderr=redact_error_text(response.stderr),
    )


def _failed_progress(partial: str, taskmemory_path: Path) -> str:
    """Expose partial output to the parent only. Never read redirected task files."""
    text = redact_error_text(partial, max_length=_TASKMEMORY_MAX_LEN)
    if taskmemory_path.is_symlink() or not taskmemory_path.is_file():
        return text
    try:
        with taskmemory_path.open(encoding="utf-8", errors="replace") as memory:
            content = memory.read(_TASKMEMORY_MAX_LEN + 1)
    except OSError:
        logger.warning("Cannot read partial task memory")
        return text
    excerpt = redact_error_text(content, max_length=_TASKMEMORY_MAX_LEN)
    if len(content) > _TASKMEMORY_MAX_LEN:
        excerpt += "\n[... truncated]"
    return f"{text}\n\nTASKMEMORY.md\n{excerpt}".strip() if excerpt else text


def _append_taskmemory(result_text: str, taskmemory_path: Path) -> str:
    """Append TASKMEMORY.md content to the result so the parent gets the full context."""
    try:
        if not taskmemory_path.is_file():
            return result_text
        content = taskmemory_path.read_text(encoding="utf-8").strip()
        if not content:
            return result_text
    except OSError:
        logger.debug("Could not read TASKMEMORY.md at %s", taskmemory_path)
        return result_text

    if len(content) > _TASKMEMORY_MAX_LEN:
        # #91: make truncation visible -- silent truncation hid detailed
        # research findings from the parent agent. Log a WARNING (for operators)
        # AND emit a suffix that tells the parent agent the original length
        # and the full file path so it can read the complete content on demand.
        original_len = len(content)
        logger.warning(
            "TASKMEMORY truncated at %s: %d chars -> %d chars "
            "(parent agent sees 'full content at' hint)",
            taskmemory_path,
            original_len,
            _TASKMEMORY_MAX_LEN,
        )
        content = (
            content[:_TASKMEMORY_MAX_LEN]
            + f"\n[... truncated -- original was {original_len} chars. "
            + f"Full content at: {taskmemory_path}]"
        )

    return f"{result_text}\n\n---\nCONTENT FROM TASKMEMORY.MD ({taskmemory_path}):\n\n{content}"
