import { formatDuration } from "../utils/format";
import "./InfoBar.css";

/** One-line summary under the question: who answered, how many tries, how long, how many rows. */
export default function InfoBar({ result }) {
  const items = [
    { label: "Provider", value: result.provider || "—" },
    { label: "Attempts", value: result.attempts, highlight: result.attempts > 1 },
    { label: "Total time", value: formatDuration(result.total_time_ms) },
    { label: "Rows", value: result.truncated ? `${result.row_count} (truncated)` : result.row_count },
  ];
  // Rules taught from the UI that were in the prompt - visible proof that teaching worked.
  if (result.rules_applied?.length) {
    items.push({ label: "Taught rules used", value: result.rules_applied.length, highlight: true,
                 title: result.rules_applied.join("\n") });
  }

  return (
    <div className="info-bar">
      {items.map((item) => (
        <span key={item.label} className={`info-bar__item ${item.highlight ? "info-bar__item--highlight" : ""}`}
              title={item.title}>
          <span className="info-bar__label">{item.label}</span>
          <strong>{item.value}</strong>
        </span>
      ))}
      {/* Only present when the backend has Langfuse keys configured. */}
      {result.trace_url && (
        <a className="info-bar__link" href={result.trace_url} target="_blank" rel="noreferrer">
          View in Langfuse ↗
        </a>
      )}
    </div>
  );
}
