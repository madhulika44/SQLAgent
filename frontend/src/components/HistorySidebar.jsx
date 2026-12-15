import "./HistorySidebar.css";

// Icon + text for each history status, so status is never shown by colour alone.
const HISTORY_STATUS = {
  ok: { icon: "✓", label: "answered" },
  declined: { icon: "ℹ", label: "declined" },
  error: { icon: "✕", label: "failed" },
};

/**
 * Left sidebar: the last 10 questions asked in this session.
 *
 * Props:
 *   history   - [{question, status: "ok" | "declined" | "error"}], newest first
 *   onSelect  - called with a question string when one is clicked
 *   disabled  - true while a question is being answered
 */
export default function HistorySidebar({ history, onSelect, disabled }) {
  return (
    <nav className="sidebar" aria-label="Recent questions">
      <section className="sidebar__section">
        <h2 className="sidebar__heading">Recent questions</h2>
        {history.length === 0 && <p className="sidebar__note">Questions you ask will appear here.</p>}
        <ul className="sidebar__list">
          {history.map((item) => {
            const status = HISTORY_STATUS[item.status];
            return (
              <li key={item.question}>
                <button
                  className={`sidebar__question sidebar__question--${item.status}`}
                  onClick={() => onSelect(item.question)}
                  disabled={disabled}
                  title={`${item.question} (${status.label})`}
                >
                  <span className="sidebar__status" aria-label={status.label}>{status.icon}</span>
                  <span className="sidebar__text">{item.question}</span>
                </button>
              </li>
            );
          })}
        </ul>
      </section>
    </nav>
  );
}
