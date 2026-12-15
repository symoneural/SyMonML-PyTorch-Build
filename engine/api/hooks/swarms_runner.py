"""Swarms Python SDK adapter and non-blocking run orchestrator for OpenAI/ChatGPT.

Reads `OPENAI_API_KEY` and `OPENAI_MODEL` strictly from server-side environment
variables, executes blocking Swarms SDK calls off the FastAPI event loop via
`asyncio.to_thread`, bounds concurrency, and records sanitized failures in
`SwarmsRunStore` without exposing internal errors or credentials.
"""

from __future__ import annotations

import asyncio
import json
import logging
import os
import re
import threading
import uuid
from collections.abc import Callable
from typing import Any

from engine.api.hooks.swarms_store import SwarmsRunStore
from shared.auth.symonoauth import get_runtime_secret

logger = logging.getLogger("symon.swarms.runner")

DEFAULT_OPENAI_MODEL = "gpt-4o-mini"
DEFAULT_AGENT_NAME = "symon-swarms-agent"
DEFAULT_MAX_LOOPS = 1
MAX_ALLOWED_LOOPS = 5
DEFAULT_MAX_CONCURRENT_RUNS = 4
MAX_CONCURRENT_RUNS = 32
MAX_RESULT_CHARS = 64_000

_MODEL_NAME_RE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._:/-]{0,119}$")


class SwarmsConfigurationError(RuntimeError):
    """Raised when server-side Swarms / OpenAI settings or SDK are missing or invalid."""


class SwarmsExecutionError(RuntimeError):
    """Raised when agent execution fails; exposes only a sanitized public message."""

    def __init__(self, public_message: str = "Agent execution failed.") -> None:
        self.public_message = public_message
        super().__init__(public_message)


def resolve_openai_model() -> str:
    """Resolve the server-controlled OpenAI model name from `OPENAI_MODEL`."""
    raw = os.environ.get("OPENAI_MODEL", "").strip()
    model = raw or DEFAULT_OPENAI_MODEL
    if not _MODEL_NAME_RE.match(model):
        raise SwarmsConfigurationError("Configured OPENAI_MODEL value is invalid.")
    return model


def resolve_openai_api_key() -> str:
    """Resolve the server-side OpenAI API key from SymonOAuth RAM runtime or process env."""
    api_key = get_runtime_secret("OPENAI_API_KEY")
    if not api_key:
        raise SwarmsConfigurationError("OPENAI_API_KEY is not configured.")
    return api_key


def resolve_max_loops() -> int:
    """Resolve bounded server-side loop count from `SWARMS_DEFAULT_MAX_LOOPS`."""
    raw = os.environ.get("SWARMS_DEFAULT_MAX_LOOPS", str(DEFAULT_MAX_LOOPS)).strip()
    try:
        parsed = int(raw)
    except ValueError:
        return DEFAULT_MAX_LOOPS
    return max(1, min(parsed, MAX_ALLOWED_LOOPS))


def resolve_max_concurrent_runs() -> int:
    """Resolve bounded server-side worker concurrency from `SWARMS_MAX_CONCURRENT_RUNS`."""
    raw = os.environ.get("SWARMS_MAX_CONCURRENT_RUNS", str(DEFAULT_MAX_CONCURRENT_RUNS)).strip()
    try:
        parsed = int(raw)
    except ValueError:
        return DEFAULT_MAX_CONCURRENT_RUNS
    return max(1, min(parsed, MAX_CONCURRENT_RUNS))


def _default_agent_factory(**kwargs: Any) -> Any:
    try:
        from swarms import Agent
    except ImportError as exc:
        raise SwarmsConfigurationError(
            "Swarms Python SDK is not installed. Install with: pip install swarms."
        ) from exc
    return Agent(**kwargs)


def _normalize_agent_output(raw_output: Any) -> str:
    if raw_output is None:
        return ""
    if isinstance(raw_output, str):
        text = raw_output
    elif isinstance(raw_output, (dict, list)):
        text = json.dumps(raw_output, ensure_ascii=False)
    else:
        text = str(raw_output)
    text = text.strip()
    if len(text) > MAX_RESULT_CHARS:
        return text[:MAX_RESULT_CHARS].rstrip() + "\n...[truncated]"
    return text


class SwarmsAgentRunner:
    """Thin adapter encapsulating the Swarms Python SDK `Agent` execution."""

    def __init__(
        self,
        *,
        agent_factory: Callable[..., Any] | None = None,
    ) -> None:
        self._agent_factory = agent_factory or _default_agent_factory

    def validate_config(self) -> str:
        """Verify server-side API key and model config, returning the active model name."""
        resolve_openai_api_key()
        return resolve_openai_model()

    def run_sync(
        self,
        *,
        task: str,
        agent_name: str = DEFAULT_AGENT_NAME,
        system_prompt: str = "",
        agent_description: str = "",
        max_loops: int | None = None,
    ) -> tuple[str, str]:
        """Run one Swarms agent synchronously using server-side OpenAI credentials/model."""
        api_key = resolve_openai_api_key()
        model_name = resolve_openai_model()
        loops = resolve_max_loops() if max_loops is None else max(1, min(int(max_loops), MAX_ALLOWED_LOOPS))

        clean_name = agent_name.strip() or DEFAULT_AGENT_NAME
        clean_desc = agent_description.strip() or f"SymonStack Swarms agent ({clean_name})"
        clean_prompt = system_prompt.strip() or None

        try:
            agent = self._agent_factory(
                agent_name=clean_name,
                agent_description=clean_desc,
                system_prompt=clean_prompt,
                model_name=model_name,
                llm_api_key=api_key,
                max_loops=loops,
                autosave=False,
                verbose=False,
                print_on=False,
                streaming_on=False,
                output_type="final",
            )
            raw_result = agent.run(task)
        except SwarmsConfigurationError:
            raise
        except Exception as exc:
            logger.error(
                "Swarms agent execution failed (agent=%s, model=%s, error_type=%s)",
                clean_name,
                model_name,
                type(exc).__name__,
            )
            raise SwarmsExecutionError("Agent execution failed.") from exc

        return _normalize_agent_output(raw_result), model_name


class SwarmsService:
    """Coordinates Neon Postgres run persistence with non-blocking Swarms execution."""

    def __init__(
        self,
        store: SwarmsRunStore,
        runner: SwarmsAgentRunner,
        *,
        max_concurrent_runs: int | None = None,
    ) -> None:
        self.store = store
        self.runner = runner
        cap = resolve_max_concurrent_runs() if max_concurrent_runs is None else max(1, int(max_concurrent_runs))
        self._semaphore = threading.BoundedSemaphore(cap)

    async def start_run(
        self,
        *,
        owner_user_id: int,
        owner_email: str,
        task: str,
        agent_name: str,
        system_prompt: str = "",
    ) -> dict[str, Any]:
        """Validate server configuration and persist a newly queued run off the event loop."""
        model_name = self.runner.validate_config()
        run_id = str(uuid.uuid4())
        return await asyncio.to_thread(
            self.store.create_run,
            run_id=run_id,
            owner_user_id=owner_user_id,
            owner_email=owner_email,
            task=task,
            agent_name=agent_name,
            system_prompt=system_prompt,
            model_name=model_name,
        )

    def execute_run_sync(
        self,
        *,
        run_id: str,
        task: str,
        agent_name: str,
        system_prompt: str = "",
        agent_description: str = "",
    ) -> dict[str, Any] | None:
        """Execute a persisted run inside a worker thread and record result or sanitized failure."""
        with self._semaphore:
            try:
                self.store.mark_running(run_id)
            except Exception:
                logger.exception("Unable to mark Swarms run %s as running", run_id)

            try:
                result_text, _model = self.runner.run_sync(
                    task=task,
                    agent_name=agent_name,
                    system_prompt=system_prompt,
                    agent_description=agent_description,
                )
            except SwarmsConfigurationError:
                logger.warning("Swarms run %s aborted due to missing/invalid server configuration", run_id)
                try:
                    return self.store.mark_failed(
                        run_id,
                        error_message="Swarms agent service is not configured.",
                    )
                except Exception:
                    logger.exception("Unable to persist configuration failure for Swarms run %s", run_id)
                    return None
            except SwarmsExecutionError as exc:
                try:
                    return self.store.mark_failed(run_id, error_message=exc.public_message)
                except Exception:
                    logger.exception("Unable to persist execution failure for Swarms run %s", run_id)
                    return None
            except Exception as exc:  # noqa: BLE001 — background worker boundary must persist safe failure
                logger.error(
                    "Unexpected Swarms service error for run %s (error_type=%s)",
                    run_id,
                    type(exc).__name__,
                )
                try:
                    return self.store.mark_failed(run_id, error_message="Agent execution failed.")
                except Exception:
                    logger.exception("Unable to persist unexpected failure for Swarms run %s", run_id)
                    return None

            try:
                return self.store.mark_completed(run_id, result=result_text)
            except Exception:
                logger.exception("Unable to persist completion for Swarms run %s", run_id)
                return None

    async def execute_run_async(
        self,
        *,
        run_id: str,
        task: str,
        agent_name: str,
        system_prompt: str = "",
        agent_description: str = "",
    ) -> dict[str, Any] | None:
        """Run Swarms agent execution in a worker thread without blocking the event loop."""
        return await asyncio.to_thread(
            self.execute_run_sync,
            run_id=run_id,
            task=task,
            agent_name=agent_name,
            system_prompt=system_prompt,
            agent_description=agent_description,
        )

    async def get_run(
        self,
        run_id: str,
        *,
        owner_user_id: int,
        is_admin: bool,
    ) -> dict[str, Any] | None:
        """Fetch a persisted run off the event loop with per-user isolation."""
        return await asyncio.to_thread(
            self.store.get_run,
            run_id,
            owner_user_id=owner_user_id,
            allow_any_owner=is_admin,
        )
