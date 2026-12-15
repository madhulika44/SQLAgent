"""
Business rules taught to the agent from the UI ("Teach the agent").

When an answer uses the wrong business definition (e.g. "late" = more than
30 minutes, but the ops team means 45), the user types the correct rule.
It's saved for the CURRENT database and added to the prompt of every later
question on that database, so the fix sticks instead of being a one-off.

Rules are stored in backend/data/business_rules.json, keyed by server +
database, so they survive restarts. They're plain business definitions, not
secrets, but the file is git-ignored because it's runtime data.
"""

import json
import threading
import uuid
from datetime import datetime
from pathlib import Path

from app.connections import ConnectionProfile

RULES_FILE = Path(__file__).resolve().parents[1] / "data" / "business_rules.json"
MAX_RULES_PER_DATABASE = 50

_lock = threading.Lock()


def database_key(profile: ConnectionProfile) -> str:
    """'localhost/FoodDeliveryDB' - the same database always gets the same rules,
    whichever login is used to reach it."""
    return f"{profile.server.strip().lower()}/{profile.database.strip().lower()}"


def _read_all() -> dict[str, list[dict]]:
    if not RULES_FILE.exists():
        return {}
    return json.loads(RULES_FILE.read_text(encoding="utf-8"))


def _write_all(data: dict[str, list[dict]]) -> None:
    RULES_FILE.parent.mkdir(parents=True, exist_ok=True)
    # Write a temporary file and swap it in, so a crash mid-write can't leave half a file.
    temp = RULES_FILE.with_suffix(".tmp")
    temp.write_text(json.dumps(data, indent=2, ensure_ascii=False), encoding="utf-8")
    temp.replace(RULES_FILE)


def list_rules(profile: ConnectionProfile) -> list[dict]:
    with _lock:
        return _read_all().get(database_key(profile), [])


def add_rule(profile: ConnectionProfile, text: str, question: str | None = None) -> dict:
    """Save a rule for this database. Raises ValueError if it's a duplicate or the limit is reached."""
    text = " ".join(text.split())          # one line, single spaces
    with _lock:
        data = _read_all()
        rules = data.setdefault(database_key(profile), [])
        if any(r["text"].lower() == text.lower() for r in rules):
            raise ValueError("This rule is already saved.")
        if len(rules) >= MAX_RULES_PER_DATABASE:
            raise ValueError(f"This database already has {MAX_RULES_PER_DATABASE} rules. Remove some first.")
        rule = {
            "id": uuid.uuid4().hex[:8],
            "text": text,
            "question": question,          # the question that prompted the rule, for context
            "created_at": datetime.now().isoformat(timespec="seconds"),
        }
        rules.append(rule)
        _write_all(data)
        return rule


def delete_rule(profile: ConnectionProfile, rule_id: str) -> bool:
    """Remove one rule. Returns False if no rule has that ID."""
    with _lock:
        data = _read_all()
        rules = data.get(database_key(profile), [])
        remaining = [r for r in rules if r["id"] != rule_id]
        if len(remaining) == len(rules):
            return False
        data[database_key(profile)] = remaining
        _write_all(data)
        return True
