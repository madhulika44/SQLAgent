import { useEffect, useState } from "react";
import { deleteRule, getRules } from "../api";

/**
 * The business rules taught for the current database, each with a Remove
 * button (handy for resetting before a demo). Reloads every time the
 * connection panel opens, so rules taught since then show up.
 *
 * Props: open (bool) - whether the surrounding panel is open
 */
export default function RulesList({ open }) {
  const [rules, setRules] = useState(null);
  const [error, setError] = useState(null);

  useEffect(() => {
    if (!open) return;
    getRules().then((data) => setRules(data.rules)).catch((e) => setError(e.message));
  }, [open]);

  async function handleDelete(id) {
    setError(null);
    try {
      await deleteRule(id);
      setRules((previous) => previous.filter((r) => r.id !== id));
    } catch (e) {
      setError(e.message);
    }
  }

  return (
    <section className="conn-current card">
      <h3 className="conn-section-title">Rules taught to the agent {rules && `(${rules.length})`}</h3>
      {error && <p className="conn-hint">Could not load the rules: {error}</p>}
      {rules?.length === 0 && (
        <p className="conn-hint">None yet. Use "Teach the agent a rule" under an answer to add one.</p>
      )}
      {rules?.length > 0 && (
        <ul className="conn-rules">
          {rules.map((rule) => (
            <li key={rule.id}>
              <div>
                <div>{rule.text}</div>
                {rule.question && <div className="conn-hint">Taught after: "{rule.question}"</div>}
              </div>
              <button className="conn-link" onClick={() => handleDelete(rule.id)}>Remove</button>
            </li>
          ))}
        </ul>
      )}
    </section>
  );
}
