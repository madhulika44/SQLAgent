import { useEffect, useMemo, useState } from "react";
import { connectDatabase, resetConnection, testConnection } from "../api";
import MessageBox from "./MessageBox";
import RulesList from "./RulesList";
import "./ConnectionPanel.css";

// The connect form is remembered between visits - but never the password.
const STORAGE_KEY = "sqlagent.connectionForm";
const EMPTY_FORM = {
  server: "localhost",
  database: "",
  auth: "sql",
  username: "",
  password: "",
  trust_server_certificate: true,
  business_context: "",
};

// Groq's free tier allows ~8,000 tokens per minute and the prompt's rules take
// ~900 of them, so a schema much above 4,000 tokens leaves room for only one
// question a minute; above 6,000 it won't fit at all and Gemini has to answer.
const TOKEN_WARN = 4000;
const TOKEN_LIMIT = 6000;

function loadSavedForm() {
  try {
    const saved = JSON.parse(localStorage.getItem(STORAGE_KEY) || "null");
    return saved ? { ...EMPTY_FORM, ...saved, password: "" } : EMPTY_FORM;
  } catch {
    return EMPTY_FORM;
  }
}

function saveForm(form) {
  try {
    const { password: _password, ...rest } = form;
    localStorage.setItem(STORAGE_KEY, JSON.stringify(rest));
  } catch {
    // Storage blocked (private window...): the form just won't be remembered.
  }
}

/**
 * Slide-in panel (from the right) for pointing the agent at another database.
 *
 *   1. Enter server, database and login, then "Test connection".
 *   2. The backend logs in, checks whether the login could change data, and
 *      lists the tables with a token estimate for each.
 *   3. Pick the tables the LLM should see, optionally describe the business
 *      rules, then "Connect".
 *
 * Props:
 *   open, onClose
 *   connection  - GET /connection response (the database in use now), or null
 *   onConnected - called with the new connection info after a switch or reset
 */
export default function ConnectionPanel({ open, onClose, connection, onConnected }) {
  const [form, setForm] = useState(loadSavedForm);
  const [test, setTest] = useState(null);          // POST /connection/test response
  const [selected, setSelected] = useState(new Set());
  const [tableFilter, setTableFilter] = useState("");
  const [busy, setBusy] = useState(null);          // "testing" | "connecting" | "resetting" | null
  const [error, setError] = useState(null);

  useEffect(() => {
    if (!open) return;
    const onKey = (event) => event.key === "Escape" && onClose();
    window.addEventListener("keydown", onKey);
    return () => window.removeEventListener("keydown", onKey);
  }, [open, onClose]);

  /** Changing any login detail means the last test no longer applies. */
  function update(field, value) {
    setForm((previous) => ({ ...previous, [field]: value }));
    if (field !== "business_context") setTest(null);
  }

  async function handleTest(event) {
    event.preventDefault();
    setBusy("testing");
    setError(null);
    setTest(null);
    try {
      const result = await testConnection(form);
      setTest(result);
      saveForm(form);
      // Small databases: everything selected. Large ones: the user picks what the questions need.
      const total = result.tables.reduce((sum, t) => sum + t.approx_tokens, 0);
      setSelected(new Set(total <= TOKEN_WARN ? result.tables.map((t) => t.name) : []));
    } catch (e) {
      setError(e.message);
    } finally {
      setBusy(null);
    }
  }

  async function handleConnect() {
    setBusy("connecting");
    setError(null);
    try {
      const info = await connectDatabase({ ...form, tables: [...selected] });
      setTest(null);
      setForm((previous) => ({ ...previous, password: "" }));
      onConnected(info);
    } catch (e) {
      setError(e.message);
    } finally {
      setBusy(null);
    }
  }

  async function handleReset() {
    setBusy("resetting");
    setError(null);
    try {
      onConnected(await resetConnection());
    } catch (e) {
      setError(e.message);
    } finally {
      setBusy(null);
    }
  }

  const selectedTokens = useMemo(
    () => (test?.tables ?? []).filter((t) => selected.has(t.name)).reduce((sum, t) => sum + t.approx_tokens, 0),
    [test, selected]
  );
  const visibleTables = (test?.tables ?? []).filter((t) =>
    t.name.toLowerCase().includes(tableFilter.trim().toLowerCase())
  );

  function toggleTable(name) {
    setSelected((previous) => {
      const next = new Set(previous);
      if (next.has(name)) next.delete(name);
      else next.add(name);
      return next;
    });
  }

  function selectVisible(checked) {
    setSelected((previous) => {
      const next = new Set(previous);
      visibleTables.forEach((t) => (checked ? next.add(t.name) : next.delete(t.name)));
      return next;
    });
  }

  const allowed = connection?.custom_connections_allowed !== false;

  return (
    <>
      {/* Same slide-in shell as the schema panel (styles in SchemaPanel.css). */}
      <div className={`schema-backdrop ${open ? "schema-backdrop--open" : ""}`} onClick={onClose} />
      <aside className={`schema-panel ${open ? "schema-panel--open" : ""}`} inert={!open} aria-label="Database connection">
        <header className="schema-panel__header">
          <div>
            <h2>Database connection</h2>
            <p className="schema-panel__meta">Point the agent at any SQL Server database</p>
          </div>
          <button className="schema-panel__close" onClick={onClose} aria-label="Close connection panel">✕</button>
        </header>

        <div className="schema-panel__body">
          {connection && <CurrentConnection connection={connection} onReset={handleReset} busy={busy} />}
          {connection && <RulesList key={`${connection.server}/${connection.database}`} open={open} />}

          {!allowed && (
            <MessageBox variant="info" title="Connecting other databases is turned off">
              The backend has ALLOW_CUSTOM_CONNECTIONS=false in its .env file.
            </MessageBox>
          )}

          {allowed && (
            <form className="conn-form card" onSubmit={handleTest}>
              <h3 className="conn-section-title">Connect another database</h3>

              <div className="conn-grid">
                <label className="conn-field">
                  <span>Server</span>
                  <input value={form.server} onChange={(e) => update("server", e.target.value)}
                         placeholder="localhost or localhost\SQLEXPRESS" required />
                </label>
                <label className="conn-field">
                  <span>Database</span>
                  <input value={form.database} onChange={(e) => update("database", e.target.value)}
                         placeholder="e.g. AdventureWorks2022" required />
                </label>
              </div>

              <fieldset className="conn-auth">
                <legend>Authentication</legend>
                <label>
                  <input type="radio" name="auth" checked={form.auth === "sql"} onChange={() => update("auth", "sql")} />
                  SQL Server login
                </label>
                <label>
                  <input type="radio" name="auth" checked={form.auth === "windows"}
                         onChange={() => update("auth", "windows")} />
                  Windows (the account the backend runs as)
                </label>
              </fieldset>

              {form.auth === "sql" && (
                <div className="conn-grid">
                  <label className="conn-field">
                    <span>Username</span>
                    <input value={form.username} onChange={(e) => update("username", e.target.value)}
                           autoComplete="username" required />
                  </label>
                  <label className="conn-field">
                    <span>Password</span>
                    <input type="password" value={form.password} onChange={(e) => update("password", e.target.value)}
                           autoComplete="current-password" />
                  </label>
                </div>
              )}

              <label className="conn-check">
                <input type="checkbox" checked={form.trust_server_certificate}
                       onChange={(e) => update("trust_server_certificate", e.target.checked)} />
                Trust server certificate (needed for a local SQL Server with a self-signed certificate)
              </label>

              <p className="conn-hint">
                A <strong>read-only login</strong> is safest. The password is kept in the backend's memory only:
                never saved to disk, logged or sent back to the browser.
              </p>

              <button className="conn-button conn-button--secondary" type="submit" disabled={busy !== null}>
                {busy === "testing" ? "Testing..." : "Test connection"}
              </button>
            </form>
          )}

          {error && <MessageBox variant="error" title="Something went wrong">{error}</MessageBox>}

          {test && (
            <section className="conn-result card">
              <p className="conn-ok">✓ {test.message}</p>

              {test.read_only ? (
                <MessageBox variant="info" title="Read-only login">
                  This login can't change data, so SQL Server itself blocks any write.
                </MessageBox>
              ) : (
                <MessageBox variant="warning" title="This login can change data">
                  {`It has: ${test.write_access.join(", ")}.\n`}
                  The agent still runs only validated SELECT queries, and rolls back every query, but a read-only
                  login is the safer choice.
                </MessageBox>
              )}

              <h3 className="conn-section-title">Tables the agent can see</h3>
              <p className="conn-hint">
                Every selected table goes into the LLM prompt with each question. Pick the ones your questions need.
              </p>

              <div className="conn-table-tools">
                <input type="search" value={tableFilter} onChange={(e) => setTableFilter(e.target.value)}
                       placeholder={`Filter ${test.tables.length} tables`} />
                <button type="button" className="conn-link" onClick={() => selectVisible(true)}>Select all</button>
                <button type="button" className="conn-link" onClick={() => selectVisible(false)}>Clear</button>
              </div>

              <ul className="conn-tables">
                {visibleTables.map((t) => (
                  <li key={t.name}>
                    <label>
                      <input type="checkbox" checked={selected.has(t.name)} onChange={() => toggleTable(t.name)} />
                      <span className="conn-tables__name">{t.name}</span>
                      <span className="conn-tables__meta">{t.columns} cols · ~{t.approx_tokens} tokens</span>
                    </label>
                  </li>
                ))}
                {test.tables.length === 0 && <li className="conn-hint">This database has no user tables.</li>}
              </ul>

              <TokenMeter tables={selected.size} tokens={selectedTokens} />

              <label className="conn-field">
                <span>Business context (optional)</span>
                <textarea rows={4} value={form.business_context} maxLength={4000}
                          onChange={(e) => update("business_context", e.target.value)}
                          placeholder={"Rules the schema can't tell the LLM, e.g.\nRevenue = SUM(NetAmount) of Paid invoices. Amounts are in USD."} />
              </label>

              <button className="conn-button" type="button" onClick={handleConnect}
                      disabled={busy !== null || selected.size === 0}>
                {busy === "connecting" ? "Loading schema..." : `Connect to ${form.database}`}
              </button>
            </section>
          )}
        </div>
      </aside>
    </>
  );
}

function CurrentConnection({ connection, onReset, busy }) {
  const tables = connection.tables ? `${connection.tables.length} selected tables` : "all tables";
  return (
    <section className="conn-current card">
      <div className="conn-current__head">
        <h3 className="conn-section-title">In use now</h3>
        <span className={`conn-badge ${connection.read_only ? "conn-badge--ok" : "conn-badge--warn"}`}>
          {connection.read_only ? "✓ Read-only" : "! Can write"}
        </span>
      </div>
      <p className="conn-current__db">
        <strong>{connection.database}</strong> on {connection.server}
      </p>
      <p className="conn-hint">
        {connection.auth === "windows" ? "Windows login" : `Login: ${connection.username}`} · {tables}
        {connection.is_default && " · demo database from .env"}
      </p>
      {!connection.is_default && (
        <button className="conn-button conn-button--secondary" onClick={onReset} disabled={busy !== null}>
          {busy === "resetting" ? "Switching..." : "Back to the demo database"}
        </button>
      )}
    </section>
  );
}

function TokenMeter({ tables, tokens }) {
  const level = tokens > TOKEN_LIMIT ? "over" : tokens > TOKEN_WARN ? "warn" : "ok";
  const notes = {
    ok: "Fits comfortably in the free-tier limits.",
    warn: "Large: Groq's free tier (~8,000 tokens a minute) will manage about one question a minute.",
    over: "Too large for Groq's free tier: Gemini will answer instead, if it's configured. Deselect tables you don't need.",
  };
  return (
    <div className={`conn-meter conn-meter--${level}`}>
      <strong>{tables} tables · ~{tokens.toLocaleString("en-IN")} schema tokens</strong>
      <span>{level === "ok" ? "✓" : "!"} {notes[level]}</span>
    </div>
  );
}
