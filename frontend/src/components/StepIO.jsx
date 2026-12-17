import { formatValue } from "../utils/format";
import { tokenizeSql } from "../utils/sqlHighlight";
import "./SqlView.css";        // the sql-token--* colours
import "./StepIO.css";

/**
 * The actual input and output of one agent step, inside a collapsible panel.
 * Whatever the backend recorded is shown as it is - the goal is full transparency:
 *   - chat messages     -> role-labelled bubbles (what the LLM really received)
 *   - SQL               -> syntax-highlighted
 *   - columns + rows    -> a small table
 *   - long text         -> scrollable box (e.g. the whole system prompt)
 *
 * Props: input, output (any JSON value), open (bool: start expanded)
 */
export default function StepIO({ input, output, open }) {
  if (input == null && output == null) return null;
  return (
    <details className="step-io" open={open}>
      <summary>Input &amp; output</summary>
      <div className="step-io__grid">
        {input != null && (
          <section>
            <h4 className="step-io__label">Input</h4>
            <Value value={input} />
          </section>
        )}
        {output != null && (
          <section>
            <h4 className="step-io__label">Output</h4>
            <Value value={output} />
          </section>
        )}
      </div>
    </details>
  );
}

const FIELD_LABELS = {
  sql: "SQL",
  sql_to_run: "SQL to run",
  raw_reply: "Raw reply",
  sent_back_to_llm: "Sent back to the LLM",
  input_tokens: "Tokens in",
  output_tokens: "Tokens out",
  llm: "LLM",
};

/** "business_context" -> "Business context" */
function fieldLabel(key) {
  return FIELD_LABELS[key] || key.charAt(0).toUpperCase() + key.slice(1).replace(/_/g, " ");
}

/** Keys whose text is SQL, so it gets highlighted. */
const SQL_KEYS = /^(sql|sql_to_run)$/;
const looksLikeSql = (text) => /^\s*(WITH|SELECT)\b/i.test(text);

function Value({ value, name = "" }) {
  if (value === null || value === undefined) return <span className="step-io__muted">—</span>;

  if (typeof value === "string") {
    if (SQL_KEYS.test(name) || looksLikeSql(value)) return <Sql text={value} />;
    // Short text inline; long text (prompts, replies) in a scrollable box.
    return value.length > 120 || value.includes("\n")
      ? <pre className="step-io__text">{value}</pre>
      : <span className="step-io__inline">{value}</span>;
  }

  if (typeof value !== "object") return <code className="step-io__inline">{String(value)}</code>;

  if (Array.isArray(value)) {
    if (value.length === 0) return <span className="step-io__muted">(none)</span>;
    if (value.every((m) => m && typeof m === "object" && "role" in m && "content" in m)) {
      return <Messages messages={value} />;
    }
    if (value.every((v) => typeof v === "string")) {
      return <ul className="step-io__list">{value.map((v, i) => <li key={i}>{v}</li>)}</ul>;
    }
    return <pre className="step-io__text">{JSON.stringify(value, null, 2)}</pre>;
  }

  // An object: one labelled row per key. Query results (columns + first_rows) become a table.
  const { columns, first_rows: rows, ...rest } = value;
  return (
    <dl className="step-io__fields">
      {Array.isArray(columns) && Array.isArray(rows) && (
        <div className="step-io__field">
          <dt>First {rows.length} row{rows.length === 1 ? "" : "s"}</dt>
          <dd><MiniTable columns={columns} rows={rows} /></dd>
        </div>
      )}
      {Object.entries(Array.isArray(columns) && Array.isArray(rows) ? rest : value).map(([key, v]) => (
        <div key={key} className="step-io__field">
          <dt>{fieldLabel(key)}</dt>
          <dd><Value value={v} name={key} /></dd>
        </div>
      ))}
    </dl>
  );
}

function Sql({ text }) {
  return (
    <pre className="step-io__text step-io__sql">
      <code>
        {tokenizeSql(text).map((token, i) => (
          <span key={i} className={`sql-token--${token.type}`}>{token.text}</span>
        ))}
      </code>
    </pre>
  );
}

const ROLE_LABELS = { user: "Sent to the LLM", assistant: "LLM replied", system: "System prompt" };

function Messages({ messages }) {
  return (
    <ol className="step-io__messages">
      {messages.map((m, i) => (
        <li key={i} className={`step-io__message step-io__message--${m.role}`}>
          <span className="step-io__role">{ROLE_LABELS[m.role] || m.role}</span>
          <pre className="step-io__text">{m.content}</pre>
        </li>
      ))}
    </ol>
  );
}

function MiniTable({ columns, rows }) {
  if (rows.length === 0) return <span className="step-io__muted">(no rows)</span>;
  return (
    <div className="step-io__table">
      <table>
        <thead>
          <tr>{columns.map((c) => <th key={c}>{c}</th>)}</tr>
        </thead>
        <tbody>
          {rows.map((row, i) => (
            <tr key={i}>{row.map((v, j) => <td key={j}>{formatValue(v, columns[j])}</td>)}</tr>
          ))}
        </tbody>
      </table>
    </div>
  );
}
