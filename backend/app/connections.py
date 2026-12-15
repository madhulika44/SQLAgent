"""
Which database the agent is talking to.

By default that's the demo database from .env (FoodDeliveryDB, read-only
login). From the UI, a user can point the agent at ANY SQL Server database
by entering a server, database and login. That connection becomes the
"active" one until the user switches again or the API restarts.

Security rules for user-entered connections:
  - The password lives in memory only. It's never written to disk, logged,
    sent to Langfuse or returned by the API.
  - We can't force someone else's login to be read-only, so we CHECK it
    (db.check_write_access) and warn in the UI. The validator still allows
    only SELECT, and db.run_query rolls back every query as an extra layer.
  - ALLOW_CUSTOM_CONNECTIONS=false in .env turns the feature off, e.g. when
    the API is reachable by people who shouldn't choose its database.

One active connection for the whole API is right for a single-user demo
tool. A multi-user product would keep one connection per user session.
"""

import threading
from dataclasses import asdict, dataclass, field, replace
from typing import Literal

from app.config import Settings, get_settings
from app.prompts import FOOD_DELIVERY_CONTEXT


@dataclass(frozen=True)
class ConnectionProfile:
    server: str
    database: str
    auth: Literal["sql", "windows"] = "sql"   # SQL Server login, or the API's own Windows account
    username: str = ""
    password: str = field(default="", repr=False)   # repr=False: never shows up in logs or tracebacks
    trust_server_certificate: bool = True
    tables: tuple[str, ...] | None = None    # tables the LLM sees; None = all of them
    business_context: str = ""               # rules the schema can't express (sent to the LLM)
    is_default: bool = False
    write_access: tuple[str, ...] = ()       # why the login can change data (empty = read-only)

    def public_dict(self) -> dict:
        """Everything except the password - safe to return from the API."""
        data = asdict(self)
        del data["password"]
        data["tables"] = list(self.tables) if self.tables is not None else None
        data["write_access"] = list(self.write_access)
        data["read_only"] = not self.write_access
        return data


def default_profile(settings: Settings | None = None) -> ConnectionProfile:
    """The demo database from .env."""
    s = settings or get_settings()
    return ConnectionProfile(
        server=s.db_server,
        database=s.db_name,
        username=s.db_readonly_user,
        password=s.db_readonly_password.get_secret_value(),
        trust_server_certificate=s.db_trust_server_certificate.lower() == "yes",
        business_context=FOOD_DELIVERY_CONTEXT,
        is_default=True,
    )


_active: ConnectionProfile | None = None
_lock = threading.Lock()


def get_active() -> ConnectionProfile:
    global _active
    with _lock:
        if _active is None:
            _active = default_profile()
        return _active


def set_active(profile: ConnectionProfile) -> None:
    global _active
    with _lock:
        _active = profile


def reset_to_default() -> ConnectionProfile:
    profile = default_profile()
    set_active(profile)
    return profile


def with_write_access(profile: ConnectionProfile, reasons: list[str]) -> ConnectionProfile:
    return replace(profile, write_access=tuple(reasons))
