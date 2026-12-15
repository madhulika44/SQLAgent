"""
FastAPI application - the web layer around the SQL Agent.

Run from the backend/ folder:
    uvicorn app.main:app --reload
Then open http://localhost:8000/docs for interactive API docs.

Endpoints:
    GET  /health           API status, DB connectivity, active LLM provider
    GET  /schema           tables, columns, descriptions, relationships
    POST /schema/refresh   re-read the schema from the database
    POST /ask              {"question": "..."} -> SQL, results, chart, trace
    GET  /examples         curated demo questions by persona and SQL concept
    GET  /connection       the database the agent is using now (never the password)
    POST /connection/test  try a server/database/login: read-only check + table list
    POST /connection       switch the agent to that database (selected tables only)
    POST /connection/reset back to the demo database from .env
    GET  /rules            business rules taught for the current database
    POST /rules            teach a rule (used by every later question on this database)
    DELETE /rules/{id}     forget a rule

Error-handling policy: the client never sees a Python stack trace. Expected
problems (bad SQL, LLM down) come back inside the /ask response's `error`
field; unexpected crashes become a generic 500 and are logged server-side.
"""

import logging
import time
import uuid
from contextlib import asynccontextmanager

from fastapi import FastAPI, HTTPException, Request
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse

from app import business_rules, connections, observability
from app.agent import SQLAgent
from app.chart import suggest_chart
from app.config import get_settings
from app.db import DatabaseError, check_connection, check_write_access
from app.examples import get_examples
from app.llm import LLMRouter
from app.models import (AskRequest, AskResponse, ConnectionInfo, ConnectionRequest, ConnectionTestResponse,
                        ExamplesResponse, HealthResponse, Rule, RuleRequest, RulesResponse, SchemaResponse)
from app.schema_loader import get_schema, is_schema_cached, list_tables, load_schema, refresh_schema, set_cached_schema

settings = get_settings()
logging.basicConfig(level=settings.log_level.upper(),
                    format="%(asctime)s %(levelname)-7s %(name)s: %(message)s", datefmt="%H:%M:%S")
logger = logging.getLogger("app.api")


@asynccontextmanager
async def lifespan(app: FastAPI):
    """Runs once when the server starts (before the first request)."""
    # Warm the schema cache so the first demo question isn't slower than the rest.
    try:
        schema = get_schema()
        logger.info("Schema cache warmed: %d tables", len(schema.tables))
    except DatabaseError as exc:
        # Don't crash: /health will report the problem and /ask retries the load.
        logger.error("Could not load schema at startup: %s", exc)

    # Build the agent once and reuse it for every request.
    try:
        app.state.agent = SQLAgent(settings, LLMRouter(settings))
        logger.info("LLM providers: %s", ", ".join(p.name for p in app.state.agent.router.providers))
    except ValueError as exc:          # no API keys configured
        app.state.agent = None
        logger.error("Agent not available: %s", exc)

    observability.check_connection()
    yield
    # On shutdown: send traces still queued in the background, so none are lost.
    observability.flush()


app = FastAPI(
    title="SQL Agent - Food Delivery",
    description="Ask business questions in plain English; get T-SQL, results and a chart suggestion.",
    version="1.0.0",
    lifespan=lifespan,
)

# CORS: browsers block calls from http://localhost:5173 (the React dev server)
# to http://localhost:8000 unless the API explicitly allows that origin.
app.add_middleware(
    CORSMiddleware,
    allow_origins=settings.cors_origin_list,
    allow_methods=["GET", "POST"],
    allow_headers=["*"],
)


@app.middleware("http")
async def log_requests(request: Request, call_next):
    """Log every request with a short ID, status code and duration."""
    request_id = uuid.uuid4().hex[:8]
    started = time.perf_counter()
    response = await call_next(request)
    duration_ms = int((time.perf_counter() - started) * 1000)
    logger.info("[%s] %s %s -> %d (%d ms)", request_id, request.method, request.url.path,
                response.status_code, duration_ms)
    response.headers["X-Request-ID"] = request_id
    return response


@app.exception_handler(Exception)
async def unhandled_exception(request: Request, exc: Exception):
    """Safety net: log the full error, but only tell the client something generic."""
    logger.exception("Unhandled error on %s %s", request.method, request.url.path)
    return JSONResponse(status_code=500, content={"detail": "Internal server error. Check the server logs."})


# ---------------------------------------------------------------------
# Endpoints
# ---------------------------------------------------------------------
# Note: endpoints that call the database or an LLM are plain `def`, not
# `async def`. pyodbc and the LLM SDKs block while waiting, and FastAPI runs
# plain `def` endpoints in a thread pool, so one slow question doesn't
# freeze the whole server.

@app.get("/", include_in_schema=False)
def root():
    return {"message": "SQL Agent API is running", "docs": "/docs"}


@app.get("/health", response_model=HealthResponse, tags=["System"])
def health(request: Request):
    db_ok, db_message = check_connection(settings)
    agent: SQLAgent | None = request.app.state.agent
    providers = agent.router.providers if agent else []
    return HealthResponse(
        status="ok" if db_ok and providers else "degraded",
        database={"ok": db_ok, "message": db_message},
        llm={
            "configured": bool(providers),
            "active_provider": providers[0].name if providers else None,
            "active_model": providers[0].model if providers else None,
            "fallback_providers": [p.name for p in providers[1:]],
        },
        schema_cached=is_schema_cached(),
    )


@app.get("/schema", response_model=SchemaResponse, tags=["Schema"])
def schema():
    try:
        return get_schema().to_dict()
    except DatabaseError as exc:
        raise HTTPException(status_code=503, detail=f"Could not read the schema: {exc}") from exc


@app.post("/schema/refresh", response_model=SchemaResponse, tags=["Schema"])
def schema_refresh():
    try:
        return refresh_schema().to_dict()
    except DatabaseError as exc:
        raise HTTPException(status_code=503, detail=f"Could not read the schema: {exc}") from exc


@app.post("/ask", response_model=AskResponse, tags=["Agent"])
def ask(body: AskRequest, request: Request):
    agent: SQLAgent | None = request.app.state.agent
    if agent is None:
        raise HTTPException(status_code=503, detail="No LLM provider configured. Set GROQ_API_KEY or GEMINI_API_KEY.")

    result = agent.ask(body.question)
    logger.info("ask: provider=%s attempts=%d rows=%d error=%s time=%dms",
                result.provider, result.attempts, result.row_count, result.error, result.total_time_ms)
    # 200 even when result.error is set: the request itself worked, and the
    # UI shows the error together with the trace so the user can see why.
    return {**result.to_dict(), "chart": suggest_chart(result.columns, result.rows)}


@app.get("/examples", response_model=ExamplesResponse, tags=["Agent"])
def examples():
    return get_examples()


# ---------------------------------------------------------------------
# Connecting another database
# ---------------------------------------------------------------------
def connection_info(profile: connections.ConnectionProfile) -> dict:
    return {**profile.public_dict(), "custom_connections_allowed": settings.allow_custom_connections}


def require_custom_connections() -> None:
    if not settings.allow_custom_connections:
        raise HTTPException(status_code=403,
                            detail="Connecting other databases is turned off (ALLOW_CUSTOM_CONNECTIONS=false).")


def profile_from_request(body: ConnectionRequest) -> connections.ConnectionProfile:
    if body.auth == "sql" and not body.username:
        raise HTTPException(status_code=400, detail="Enter a username, or choose Windows authentication.")
    return connections.ConnectionProfile(
        server=body.server,
        database=body.database,
        auth=body.auth,
        username=body.username if body.auth == "sql" else "",
        password=body.password.get_secret_value() if body.auth == "sql" else "",
        trust_server_certificate=body.trust_server_certificate,
        tables=tuple(body.tables) if body.tables is not None else None,
        business_context=body.business_context.strip(),
    )


def login_and_check(profile: connections.ConnectionProfile) -> tuple[str, list[str]]:
    """Log in, then find out whether the login could change data. 400 if it can't log in."""
    ok, message = check_connection(settings, profile)
    if not ok:
        raise HTTPException(status_code=400, detail=f"Could not connect: {message}")
    try:
        return message, check_write_access(settings, profile)
    except DatabaseError as exc:
        raise HTTPException(status_code=400, detail=f"Connected, but could not check permissions: {exc}") from exc


@app.get("/connection", response_model=ConnectionInfo, tags=["Connection"])
def get_connection_info():
    return connection_info(connections.get_active())


@app.post("/connection/test", response_model=ConnectionTestResponse, tags=["Connection"])
def test_connection(body: ConnectionRequest):
    """Check a connection without switching to it, and list its tables for the picker."""
    require_custom_connections()
    profile = profile_from_request(body)
    message, write_access = login_and_check(profile)
    try:
        tables = list_tables(profile, settings)
    except DatabaseError as exc:
        raise HTTPException(status_code=400, detail=f"Connected, but could not list the tables: {exc}") from exc
    logger.info("Connection test: %s/%s ok, %d tables, write access: %s",
                profile.server, profile.database, len(tables), write_access or "none")
    return {"message": message, "read_only": not write_access, "write_access": write_access, "tables": tables}


@app.post("/connection", response_model=ConnectionInfo, tags=["Connection"])
def connect(body: ConnectionRequest):
    """Switch the agent to another database. The switch only happens once its
    schema has loaded, so a failed attempt leaves the current database in place."""
    require_custom_connections()
    if body.tables is not None and not body.tables:
        raise HTTPException(status_code=400, detail="Select at least one table.")
    profile = profile_from_request(body)
    _, write_access = login_and_check(profile)
    profile = connections.with_write_access(profile, write_access)

    if profile.tables is not None:
        known = {t["name"] for t in list_tables(profile, settings)}
        unknown = sorted(set(profile.tables) - known)
        if unknown:
            raise HTTPException(status_code=400, detail=f"Unknown table(s): {', '.join(unknown)}")
    try:
        schema = load_schema(settings, profile)
    except DatabaseError as exc:
        raise HTTPException(status_code=400, detail=f"Could not read the schema: {exc}") from exc
    if not schema.tables:
        raise HTTPException(status_code=400, detail="This database has no tables the agent can use.")

    set_cached_schema(profile, schema)
    connections.set_active(profile)
    logger.info("Switched to %s/%s: %d tables, read-only: %s",
                profile.server, profile.database, len(schema.tables), not write_access)
    return connection_info(profile)


@app.post("/connection/reset", response_model=ConnectionInfo, tags=["Connection"])
def reset_connection():
    """Back to the demo database from .env."""
    profile = connections.reset_to_default()
    logger.info("Switched back to the default database %s", profile.database)
    return connection_info(profile)


# ---------------------------------------------------------------------
# Business rules taught from the UI
# ---------------------------------------------------------------------
@app.get("/rules", response_model=RulesResponse, tags=["Rules"])
def get_rules():
    profile = connections.get_active()
    return {"database": profile.database, "rules": business_rules.list_rules(profile)}


@app.post("/rules", response_model=Rule, tags=["Rules"])
def add_rule(body: RuleRequest):
    """Teach the agent a business rule for the current database. Every later
    question on this database gets it in the prompt."""
    profile = connections.get_active()
    try:
        rule = business_rules.add_rule(profile, body.text, body.question)
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    logger.info("Rule taught for %s: %s", profile.database, rule["text"])
    return rule


@app.delete("/rules/{rule_id}", tags=["Rules"])
def delete_rule(rule_id: str):
    profile = connections.get_active()
    if not business_rules.delete_rule(profile, rule_id):
        raise HTTPException(status_code=404, detail="No rule with that ID for this database.")
    logger.info("Rule %s removed for %s", rule_id, profile.database)
    return {"deleted": rule_id}
