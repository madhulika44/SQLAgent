"""
Langfuse tracing: a permanent record of every question the agent answers.

The agent already builds a trace for the UI, but that trace disappears with
the response. Langfuse keeps it, so you can look back at any question later
and see the exact prompt, the model's reply, token usage, retries and timings.

One question = one Langfuse trace, shaped like this:

    sql-agent                      (agent)      question -> SQL + row count
    ├── load_schema                (span)
    ├── attempt-1                  (chain)
    │   ├── llm:groq               (generation) prompt, reply, tokens
    │   ├── validate_sql           (guardrail)
    │   └── execute_sql            (tool)       error -> retry
    └── attempt-2                  (chain)
        └── ...

Tracing is OPTIONAL. With no LANGFUSE_* keys in .env every helper here does
nothing and the agent works exactly as before. Langfuse sends data from a
background thread, so a slow or unreachable Langfuse never slows down or
breaks a question.
"""

import logging
from contextlib import contextmanager
from functools import lru_cache

from langfuse import Langfuse

from app.config import get_settings

logger = logging.getLogger(__name__)


class _NoOpObservation:
    """Stands in for a Langfuse observation when tracing is off."""

    def update(self, **kwargs):
        return self


_NOOP = _NoOpObservation()


@lru_cache
def get_langfuse() -> Langfuse | None:
    """The Langfuse client, or None when no keys are configured."""
    s = get_settings()
    secret_key = s.langfuse_secret_key.get_secret_value()
    if not (s.langfuse_public_key and secret_key):
        return None
    # Keys are passed explicitly: pydantic-settings reads .env but doesn't put
    # the values into os.environ, where the SDK would otherwise look.
    return Langfuse(public_key=s.langfuse_public_key, secret_key=secret_key, base_url=s.langfuse_base_url)


@contextmanager
def observe(name: str, as_type: str = "span", **kwargs):
    """Record the block as a Langfuse observation nested under the current one.
    Yields an object with .update(...) - a no-op when tracing is off."""
    client = get_langfuse()
    if client is None:
        yield _NOOP
        return
    with client.start_as_current_observation(name=name, as_type=as_type, **kwargs) as observation:
        yield observation


_trace_url_failed = False


def current_trace_url() -> str | None:
    """Link to the current trace in the Langfuse UI (None when tracing is off).
    The first call asks Langfuse for the project ID; later calls use a cached value.
    If that first call fails (Langfuse unreachable), we stop asking, so an
    offline demo doesn't wait on a network timeout for every question."""
    global _trace_url_failed
    client = get_langfuse()
    if client is None or _trace_url_failed:
        return None
    try:
        return client.get_trace_url()
    except Exception as exc:          # a missing link must never fail the question
        _trace_url_failed = True
        logger.warning("Could not build the Langfuse trace URL, so links are off until restart: %s", exc)
        return None


def check_connection() -> None:
    """Log whether tracing is on and the keys work. Called once at API startup."""
    client = get_langfuse()
    if client is None:
        logger.info("Langfuse tracing is off (no LANGFUSE_PUBLIC_KEY / LANGFUSE_SECRET_KEY in .env)")
        return
    try:
        if client.auth_check():
            logger.info("Langfuse tracing is on: %s", get_settings().langfuse_base_url)
        else:
            logger.error("Langfuse rejected the keys - check LANGFUSE_* in .env")
    except Exception as exc:
        logger.error("Could not reach Langfuse at %s: %s", get_settings().langfuse_base_url, exc)


def flush() -> None:
    """Send any traces still waiting in the background queue (call before exiting)."""
    client = get_langfuse()
    if client is not None:
        client.flush()
