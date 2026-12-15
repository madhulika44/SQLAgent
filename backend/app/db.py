"""
Database access for the ACTIVE connection (see connections.py).

For the demo database that's the read-only login `sql_agent_reader`. This is
guardrail #3: even if a harmful query slipped past the prompt rules and the
validator, SQL Server itself would refuse to change anything.

A database the user connects to from the UI may use a login that CAN write.
For those, check_write_access() tells the UI to warn, and run_query() runs
every query inside a transaction that is always rolled back, so even a
write that got past the validator would be undone.
"""

import logging
import re
from dataclasses import dataclass
from datetime import date, datetime, time
from decimal import Decimal

import pyodbc

from app.config import Settings, get_settings
from app.connections import ConnectionProfile, get_active

logger = logging.getLogger(__name__)


class DatabaseError(Exception):
    """A query failed. The message is cleaned up so it can be shown to a
    user or sent back to the LLM as a hint for fixing its SQL."""


@dataclass
class QueryResult:
    columns: list[str]
    rows: list[list]          # JSON-safe values only
    truncated: bool           # True if more rows existed than we returned


def odbc_value(value: str) -> str:
    """Wrap a value in {braces} for an ODBC connection string. Without this,
    a server name like "x;UID=sa" typed into the UI could add its own settings."""
    return "{" + value.replace("}", "}}") + "}"


def build_connection_string(profile: ConnectionProfile, driver: str) -> str:
    parts = [
        f"DRIVER={odbc_value(driver)}",
        f"SERVER={odbc_value(profile.server)}",
        f"DATABASE={odbc_value(profile.database)}",
    ]
    if profile.auth == "windows":
        # The Windows account the API runs as - no username or password.
        parts.append("Trusted_Connection=yes")
    else:
        parts += [f"UID={odbc_value(profile.username)}", f"PWD={odbc_value(profile.password)}"]
    parts += [
        # Driver 18 encrypts by default; local SQL Server has a self-signed certificate.
        f"TrustServerCertificate={'yes' if profile.trust_server_certificate else 'no'}",
        "Encrypt=yes",
        "ApplicationIntent=ReadOnly",
    ]
    return ";".join(parts)


def get_connection(settings: Settings | None = None, profile: ConnectionProfile | None = None) -> pyodbc.Connection:
    """Open a new connection to `profile` (default: the active connection).
    A fresh connection per request keeps things simple and safe (no shared
    state between questions)."""
    settings = settings or get_settings()
    profile = profile or get_active()
    try:
        # timeout= here is the LOGIN timeout (seconds to wait for the server).
        # autocommit=False: every query runs in a transaction, which run_query always rolls back.
        conn = pyodbc.connect(build_connection_string(profile, settings.db_driver), timeout=10, autocommit=False)
    except pyodbc.Error as exc:
        raise DatabaseError(clean_error_message(exc)) from exc
    # conn.timeout is the QUERY timeout: SQL Server cancels slower queries.
    conn.timeout = settings.query_timeout_seconds
    return conn


def clean_error_message(exc: pyodbc.Error) -> str:
    """pyodbc errors look like:
        ('42S22', "[42S22] [Microsoft][ODBC Driver 18 for SQL Server][SQL Server]
          Invalid column name 'Revenue'. (207) (SQLExecDirectW)")
    Keep just the human-readable part: "Invalid column name 'Revenue'." """
    raw = str(exc.args[1]) if len(exc.args) > 1 else str(exc)
    message = re.sub(r"\[[^\]]*\]", "", raw)                     # drop [..] prefixes
    message = re.sub(r"\(\d+\)\s*\(SQL\w+\)", "", message)        # drop "(207) (SQLExecDirectW)"
    message = re.sub(r"\s*\(SQL\w+\)", "", message)
    message = re.sub(r"\s+", " ", message).strip(" ;")
    if "Query timeout expired" in raw or "HYT00" in str(exc.args[0]):
        return "The query took too long and was cancelled (query timeout)."
    return message or raw


def to_json_safe(value):
    """Convert database values into types that JSON (and the React UI) understand."""
    if isinstance(value, Decimal):
        # Whole numbers stay ints (counts, IDs); money/averages become floats.
        return int(value) if value == value.to_integral_value() else float(value)
    if isinstance(value, (datetime, date, time)):
        return value.isoformat()
    if isinstance(value, (bytes, bytearray)):
        return value.hex()
    return value     # str, int, float, bool and None are already JSON-safe


def run_query(sql: str, max_rows: int, settings: Settings | None = None,
              profile: ConnectionProfile | None = None) -> QueryResult:
    """Execute a SELECT and return at most `max_rows` rows.

    The validator already adds TOP to the query; fetchmany() is a second,
    independent limit in case a query (e.g. a UNION) still returns more."""
    conn = get_connection(settings, profile)
    try:
        cursor = conn.cursor()
        cursor.execute(sql)
        if cursor.description is None:
            raise DatabaseError("The statement did not return a result set.")
        columns = [col[0] or f"column_{i + 1}" for i, col in enumerate(cursor.description)]
        raw_rows = cursor.fetchmany(max_rows + 1)   # one extra row tells us if there were more
        rows = [[to_json_safe(v) for v in row] for row in raw_rows[:max_rows]]
        return QueryResult(columns=columns, rows=rows, truncated=len(raw_rows) > max_rows)
    except pyodbc.Error as exc:
        raise DatabaseError(clean_error_message(exc)) from exc
    finally:
        # Nothing an analytics query does should ever be kept.
        try:
            conn.rollback()
        except pyodbc.Error:
            pass
        conn.close()


def check_connection(settings: Settings | None = None,
                     profile: ConnectionProfile | None = None) -> tuple[bool, str]:
    """Used by /health and the connect form: can we log in and run a trivial query?"""
    try:
        result = run_query("SELECT DB_NAME() AS DatabaseName, SUSER_NAME() AS LoginName", 1, settings, profile)
        db_name, login = result.rows[0]
        return True, f"Connected to {db_name} as {login}"
    except DatabaseError as exc:
        return False, str(exc)


# Each check: (column alias, SQL expression, reason shown to the user when it returns 1).
WRITE_ACCESS_CHECKS = [
    ("IsSysadmin", "IS_SRVROLEMEMBER('sysadmin')", "server administrator (sysadmin)"),
    ("IsDbOwner", "IS_ROLEMEMBER('db_owner')", "database owner (db_owner)"),
    ("IsDataWriter", "IS_ROLEMEMBER('db_datawriter')", "member of db_datawriter"),
    ("IsDdlAdmin", "IS_ROLEMEMBER('db_ddladmin')", "member of db_ddladmin"),
    ("CanInsert", "HAS_PERMS_BY_NAME(DB_NAME(), 'DATABASE', 'INSERT')", "INSERT permission"),
    ("CanUpdate", "HAS_PERMS_BY_NAME(DB_NAME(), 'DATABASE', 'UPDATE')", "UPDATE permission"),
    ("CanDelete", "HAS_PERMS_BY_NAME(DB_NAME(), 'DATABASE', 'DELETE')", "DELETE permission"),
    ("CanAlter", "HAS_PERMS_BY_NAME(DB_NAME(), 'DATABASE', 'ALTER')", "ALTER permission"),
    ("CanCreateTable", "HAS_PERMS_BY_NAME(DB_NAME(), 'DATABASE', 'CREATE TABLE')", "CREATE TABLE permission"),
]


def check_write_access(settings: Settings | None = None, profile: ConnectionProfile | None = None) -> list[str]:
    """Reasons this login could change data; an empty list means read-only.

    Best effort: it checks server/database roles and database-wide
    permissions. A GRANT on a single table wouldn't show up here, which is
    one more reason the validator and the rollback stay in place."""
    sql = "SELECT " + ", ".join(f"{expr} AS {alias}" for alias, expr, _ in WRITE_ACCESS_CHECKS)
    row = run_query(sql, 1, settings, profile).rows[0]
    return [reason for (_, _, reason), value in zip(WRITE_ACCESS_CHECKS, row) if value == 1]
