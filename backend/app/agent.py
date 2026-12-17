"""
The SQL Agent: the loop that turns a question into an answer.

    question
       |
       v
    load schema (cached) -> build system prompt
       |
       v
    +-> call LLM -> parse JSON -> validate SQL -> execute on SQL Server --> result
    |                  |              |                  |
    |               bad JSON      rejected          SQL error
    |                  |              |                  |
    +------------------+--------------+------------------+
           feed the problem back to the LLM and try again
                    (up to AGENT_MAX_RETRIES retries)

Every step is recorded in a TRACE (name, what happened, duration, and the
step's actual INPUT and OUTPUT) so the UI can show exactly how the agent
"thinks" - and so you can learn from it.
The same steps are also sent to Langfuse (see observability.py), which keeps
them after the response is gone.

No agent framework is used: this file IS the agent.
"""

import json
import logging
import re
import time
from dataclasses import asdict, dataclass, field
from typing import Any

from app import observability, prompts
from app import business_rules, connections
from app.config import Settings, get_settings
from app.db import DatabaseError, run_query
from app.llm import AllProvidersFailedError, ChatMessage, LLMRouter
from app.schema_loader import get_schema, is_schema_cached
from app.validator import validate_sql

logger = logging.getLogger(__name__)

MAX_QUESTION_LENGTH = 1000
TRACE_PREVIEW_ROWS = 5      # rows shown in the execute_sql step's output (the Result tab has them all)


def message_dicts(messages: list[ChatMessage]) -> list[dict]:
    """The conversation as plain dicts, for the trace."""
    return [{"role": m.role, "content": m.content} for m in messages]


@dataclass
class TraceStep:
    step: str                 # e.g. "call_llm", "validate_sql", "execute_sql"
    status: str               # "ok", "error" or "info"
    detail: str               # human-readable description of what happened
    duration_ms: int = 0
    attempt: int | None = None
    sql: str | None = None
    data: dict = field(default_factory=dict)   # extra details (provider, row count, ...)
    input: Any = None                          # what went into this step (shown in the UI's trace)
    output: Any = None                         # what came out of it


@dataclass
class AgentResult:
    question: str
    sql: str | None = None
    explanation: str | None = None
    columns: list[str] = field(default_factory=list)
    rows: list[list] = field(default_factory=list)
    row_count: int = 0
    truncated: bool = False
    attempts: int = 0
    provider: str | None = None
    total_time_ms: int = 0
    trace: list[TraceStep] = field(default_factory=list)
    error: str | None = None
    trace_url: str | None = None      # link to this run in Langfuse (None if tracing is off)
    rules_applied: list[str] = field(default_factory=list)   # rules taught from the UI, sent to the LLM
    assumptions: list[str] = field(default_factory=list)     # definitions the LLM chose itself (shown in the UI)

    def to_dict(self) -> dict:
        return asdict(self)


class ResponseFormatError(Exception):
    """The LLM's reply wasn't the JSON object we asked for."""


def parse_llm_response(text: str) -> tuple[str | None, str, list[str]]:
    """Extract (sql, explanation, assumptions) from the model's reply.

    We asked for pure JSON, but models sometimes wrap it in ```json fences or
    add a sentence before it, so we look for the outermost {...} block."""
    cleaned = re.sub(r"^```(?:json)?\s*|\s*```$", "", text.strip(), flags=re.IGNORECASE)
    start, end = cleaned.find("{"), cleaned.rfind("}")
    if start == -1 or end <= start:
        raise ResponseFormatError("no JSON object found in the reply")
    try:
        # strict=False: accept raw line breaks inside strings - models often put
        # multi-line SQL in the "sql" value without escaping the line breaks.
        data = json.loads(cleaned[start:end + 1], strict=False)
    except json.JSONDecodeError as exc:
        raise ResponseFormatError(f"invalid JSON ({exc.msg})") from exc
    if not isinstance(data, dict) or "sql" not in data:
        raise ResponseFormatError('the JSON object has no "sql" key')

    sql = data.get("sql")
    if sql is not None and not isinstance(sql, str):
        raise ResponseFormatError('"sql" must be a string or null')
    sql = sql.strip() if sql else None
    explanation = str(data.get("explanation") or "").strip()
    # Optional: older replies (and some models) leave it out, which is fine.
    assumptions = data.get("assumptions") or []
    if isinstance(assumptions, str):
        assumptions = [assumptions]
    assumptions = [str(a).strip() for a in assumptions if isinstance(a, (str, int, float)) and str(a).strip()]
    return sql or None, explanation, assumptions


class SQLAgent:
    def __init__(self, settings: Settings | None = None, router: LLMRouter | None = None):
        self.settings = settings or get_settings()
        self.router = router or LLMRouter(self.settings)

    # -----------------------------------------------------------------
    # Public entry point
    # -----------------------------------------------------------------
    def ask(self, question: str) -> AgentResult:
        started = time.perf_counter()
        result = AgentResult(question=(question or "").strip())
        # Capture the active connection once, so switching databases in the UI
        # while this question runs can't mix one database's schema with another's.
        profile = connections.get_active()
        with observability.observe("sql-agent", as_type="agent", input={"question": result.question},
                                   metadata={"database": profile.database, "server": profile.server}) as run:
            try:
                self._run(result, profile)
            except Exception as exc:     # last-resort safety net: never crash the caller
                logger.exception("Unexpected agent error")
                result.error = f"Unexpected error: {type(exc).__name__}"
                self._add(result, "agent", "error", f"Unexpected error: {exc}")
            result.total_time_ms = int((time.perf_counter() - started) * 1000)
            run.update(
                output={"sql": result.sql, "explanation": result.explanation, "assumptions": result.assumptions,
                        "row_count": result.row_count, "error": result.error},
                metadata={"provider": result.provider, "attempts": result.attempts,
                          "total_time_ms": result.total_time_ms, "rules_applied": result.rules_applied},
                level="ERROR" if result.error else "DEFAULT",
                status_message=result.error,
            )
            result.trace_url = observability.current_trace_url()
        return result

    # -----------------------------------------------------------------
    # The loop
    # -----------------------------------------------------------------
    def _run(self, result: AgentResult, profile: connections.ConnectionProfile) -> None:
        # Step 0: sanity-check the question itself.
        if not result.question:
            result.error = "Please enter a question."
            return
        if len(result.question) > MAX_QUESTION_LENGTH:
            result.error = f"The question is too long (max {MAX_QUESTION_LENGTH} characters)."
            return

        # Step 1: schema (cached after the first call).
        t = time.perf_counter()
        was_cached = is_schema_cached(profile)
        with observability.observe("load_schema", metadata={"cached": was_cached}) as span:
            try:
                schema = get_schema(profile)
            except DatabaseError as exc:
                result.error = f"Could not read the database schema: {exc}"
                self._add(result, "load_schema", "error", result.error, t)
                span.update(level="ERROR", status_message=result.error)
                return
        self._add(result, "load_schema", "ok",
                  f"{len(schema.tables)} tables, {len(schema.relationships)} relationships "
                  f"({'from cache' if was_cached else 'read from database'})", t,
                  input={"server": profile.server, "database": profile.database,
                         "tables_selected": list(profile.tables) if profile.tables is not None else "all"},
                  output={"tables": [f"{tb.name}: {', '.join(c.name for c in tb.columns)}" for tb in schema.tables],
                          "relationships": [f"{r.from_table}.{r.from_column} -> {r.to_table}.{r.to_column}"
                                            for r in schema.relationships]})

        # Step 2: system prompt = rules + schema + business context (+ rules taught from the UI).
        t = time.perf_counter()
        result.rules_applied = [rule["text"] for rule in business_rules.list_rules(profile)]
        if result.rules_applied:
            self._add(result, "apply_rules", "info",
                      f"{len(result.rules_applied)} rule(s) taught by users added to the prompt: "
                      + "; ".join(result.rules_applied), t, data={"rules": result.rules_applied},
                      input={"saved_rules": result.rules_applied},
                      output="Added to the BUSINESS CONTEXT section of the system prompt (see Build prompt).")
        system_prompt = prompts.build_system_prompt(schema.to_prompt_text(), schema.database,
                                                    self.settings.agent_max_rows, profile.business_context,
                                                    result.rules_applied)
        messages = [ChatMessage("user", prompts.build_question_message(result.question))]
        self._add(result, "build_prompt", "ok",
                  f"System prompt with schema: {len(system_prompt):,} characters "
                  f"(~{len(system_prompt) // 4:,} tokens)", t,
                  input={"question": result.question,
                         "business_context": profile.business_context or "(none)",
                         "taught_rules": result.rules_applied},
                  output={"system_prompt": system_prompt, "messages": message_dicts(messages)})

        # Step 3: the attempt loop.
        max_attempts = 1 + self.settings.agent_max_retries
        last_problem = ""
        for attempt in range(1, max_attempts + 1):
            result.attempts = attempt
            # Everything for one attempt is grouped under one span in Langfuse.
            with observability.observe(f"attempt-{attempt}", as_type="chain") as attempt_span:
                # 3a. Ask the LLM.
                t = time.perf_counter()
                # The system prompt is shown once, in the build_prompt step; here, just the conversation.
                sent = {"system_prompt": f"(the {len(system_prompt):,}-character prompt from Build prompt)",
                        "messages": message_dicts(messages)}
                try:
                    routed = self.router.generate(system_prompt, messages)
                except AllProvidersFailedError as exc:
                    result.error = str(exc)
                    self._add(result, "call_llm", "error", str(exc), t, attempt, input=sent, output={"error": str(exc)})
                    attempt_span.update(level="ERROR", status_message=result.error)
                    return
                for failure in routed.failures:
                    self._add(result, "llm_fallback", "info",
                              f"{failure.provider} failed ({failure.message}); fell back to the next provider",
                              attempt=attempt, data={"failed_provider": failure.provider,
                                                     "rate_limited": failure.rate_limited})
                if routed.waited_seconds:
                    self._add(result, "rate_limit_wait", "info",
                              f"Waited {routed.waited_seconds:.1f}s for a rate limit to reset, then retried",
                              attempt=attempt)
                response = routed.response
                result.provider = response.provider
                messages.append(ChatMessage("assistant", response.text))
                self._add(result, "call_llm", "ok", f"{response.provider} ({response.model}) answered", t, attempt,
                          data={"provider": response.provider, "model": response.model},
                          input=sent,
                          output={"raw_reply": response.text, "provider": response.provider, "model": response.model,
                                  "input_tokens": response.input_tokens, "output_tokens": response.output_tokens})

                # 3b. Parse the JSON reply.
                t = time.perf_counter()
                try:
                    sql, explanation, assumptions = parse_llm_response(response.text)
                except ResponseFormatError as exc:
                    last_problem = f"Unusable LLM reply: {exc}"
                    self._add(result, "parse_response", "error", last_problem, t, attempt,
                              data={"raw_reply": response.text[:500]}, input=response.text,
                              output={"error": str(exc),
                                      "sent_back_to_llm": prompts.build_format_error_message(str(exc))})
                    messages.append(ChatMessage("user", prompts.build_format_error_message(str(exc))))
                    attempt_span.update(level="WARNING", status_message=last_problem)
                    continue
                result.explanation = explanation
                result.assumptions = assumptions
                if sql is None:
                    # The model declined: unanswerable, or a request to modify data.
                    result.sql = None
                    self._add(result, "parse_response", "info", f"No SQL generated: {explanation}", t, attempt,
                              input=response.text, output={"sql": None, "explanation": explanation})
                    attempt_span.update(output={"declined": explanation})
                    return
                # Assumptions aren't shown on the answer itself; the trace keeps them for anyone checking.
                detail = "Got SQL and explanation"
                if assumptions:
                    detail += ". Assumed: " + "; ".join(assumptions)
                self._add(result, "parse_response", "ok", detail, t, attempt, sql=sql,
                          data={"assumptions": assumptions}, input=response.text,
                          output={"sql": sql, "explanation": explanation, "assumptions": assumptions})

                # 3c. Validate (guardrail #2).
                t = time.perf_counter()
                with observability.observe("validate_sql", as_type="guardrail", input=sql) as span:
                    check = validate_sql(sql, self.settings.agent_max_rows)
                    span.update(output={"valid": check.is_valid, "sql": check.sql, "changes": check.changes},
                                level="DEFAULT" if check.is_valid else "WARNING",
                                status_message=check.reason or None)
                if not check.is_valid:
                    last_problem = f"Validator rejected the query: {check.reason}"
                    self._add(result, "validate_sql", "error", last_problem, t, attempt, sql=sql, input=sql,
                              output={"valid": False, "reason": check.reason,
                                      "sent_back_to_llm": prompts.build_validation_error_message(check.reason)})
                    messages.append(ChatMessage("user", prompts.build_validation_error_message(check.reason)))
                    attempt_span.update(level="WARNING", status_message=last_problem)
                    continue
                result.sql = check.sql
                self._add(result, "validate_sql", "ok",
                          "Passed: single read-only SELECT" + (f"; {'; '.join(check.changes)}" if check.changes else ""),
                          t, attempt, sql=check.sql, input=sql,
                          output={"valid": True, "changes": check.changes, "sql_to_run": check.sql})

                # 3d. Execute with the read-only login (guardrail #3).
                t = time.perf_counter()
                with observability.observe("execute_sql", as_type="tool", input=check.sql) as span:
                    try:
                        query = run_query(check.sql, self.settings.agent_max_rows, self.settings, profile)
                    except DatabaseError as exc:
                        db_error = str(exc)
                        span.update(level="ERROR", status_message=db_error)
                        query = None
                    else:
                        # Only a preview of the rows: enough to check the answer, small enough to store.
                        span.update(output={"row_count": len(query.rows), "truncated": query.truncated,
                                            "columns": query.columns, "first_rows": query.rows[:10]})
                if query is None:
                    last_problem = f"SQL Server error: {db_error}"
                    self._add(result, "execute_sql", "error", last_problem, t, attempt, sql=check.sql,
                              input=check.sql,
                              output={"error": db_error,
                                      "sent_back_to_llm": prompts.build_database_error_message(db_error)})
                    messages.append(ChatMessage("user", prompts.build_database_error_message(db_error)))
                    attempt_span.update(level="WARNING", status_message=last_problem)
                    continue

                result.columns, result.rows = query.columns, query.rows
                result.row_count, result.truncated = len(query.rows), query.truncated
                self._add(result, "execute_sql", "ok",
                          f"Returned {result.row_count} row(s)" + (" (truncated)" if query.truncated else ""),
                          t, attempt, sql=check.sql, data={"row_count": result.row_count}, input=check.sql,
                          output={"columns": query.columns, "first_rows": query.rows[:TRACE_PREVIEW_ROWS],
                                  "row_count": result.row_count, "truncated": query.truncated})
                attempt_span.update(output={"sql": check.sql, "row_count": result.row_count})
                return   # success

        result.error = f"Could not produce a working query after {max_attempts} attempts. Last problem: {last_problem}"
        self._add(result, "agent", "error", result.error)

    # -----------------------------------------------------------------
    # Trace helper
    # -----------------------------------------------------------------
    @staticmethod
    def _add(result: AgentResult, step: str, status: str, detail: str, started: float | None = None,
             attempt: int | None = None, sql: str | None = None, data: dict | None = None,
             input: Any = None, output: Any = None) -> None:
        duration = int((time.perf_counter() - started) * 1000) if started is not None else 0
        result.trace.append(TraceStep(step, status, detail, duration, attempt, sql, data or {}, input, output))
        logger.debug("[%s] %s: %s", status, step, detail)
