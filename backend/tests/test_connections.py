"""
Tests for connecting other databases: connection strings, what the API may
reveal, per-database prompt context, and the on/off switch.
No database needed.
"""

from fastapi.testclient import TestClient

from app import main, prompts
from app.connections import ConnectionProfile
from app.db import build_connection_string
from app.schema_loader import display_name

DRIVER = "ODBC Driver 18 for SQL Server"


def test_sql_login_connection_string():
    cs = build_connection_string(ConnectionProfile("localhost", "Shop", username="reader", password="pw"), DRIVER)
    assert "SERVER={localhost}" in cs and "DATABASE={Shop}" in cs
    assert "UID={reader}" in cs and "PWD={pw}" in cs
    assert "Trusted_Connection" not in cs


def test_windows_auth_sends_no_username_or_password():
    cs = build_connection_string(ConnectionProfile("localhost", "Shop", auth="windows"), DRIVER)
    assert "Trusted_Connection=yes" in cs
    assert "UID=" not in cs and "PWD=" not in cs


def test_values_cannot_inject_extra_connection_settings():
    """A ';' inside a value must stay part of that value, not start a new setting."""
    profile = ConnectionProfile("localhost;Database=master", "Shop", username="u", password="p};UID=sa")
    cs = build_connection_string(profile, DRIVER)
    assert "SERVER={localhost;Database=master}" in cs
    assert "PWD={p}};UID=sa}" in cs           # '}' is escaped by doubling


def test_public_dict_never_contains_the_password():
    data = ConnectionProfile("localhost", "Shop", username="u", password="secret").public_dict()
    assert "password" not in data
    assert "secret" not in str(data)
    assert "secret" not in repr(ConnectionProfile("localhost", "Shop", password="secret"))


def test_read_only_follows_write_access():
    assert ConnectionProfile("s", "d").public_dict()["read_only"] is True
    assert ConnectionProfile("s", "d", write_access=("db_owner",)).public_dict()["read_only"] is False


def test_display_name_keeps_dbo_tables_short():
    assert display_name("dbo", "Orders") == "Orders"
    assert display_name("Sales", "Customer") == "Sales.Customer"


def test_prompt_uses_the_database_business_context():
    prompt = prompts.build_system_prompt("## T", "Shop", 200, "Revenue = SUM(NetAmountUSD).")
    assert "Revenue = SUM(NetAmountUSD)." in prompt
    assert "food delivery" not in prompt       # no demo-database rules leak into other databases


def test_prompt_without_context_tells_the_model_to_infer():
    assert prompts.NO_CONTEXT in prompts.build_system_prompt("## T", "Shop", 200, "  ")


def test_custom_connections_can_be_turned_off(monkeypatch):
    monkeypatch.setattr(main.settings, "allow_custom_connections", False)
    client = TestClient(main.app)          # no `with`: skip startup, no database needed
    body = {"server": "localhost", "database": "Shop", "auth": "windows"}
    assert client.post("/connection/test", json=body).status_code == 403
    assert client.post("/connection", json=body).status_code == 403
