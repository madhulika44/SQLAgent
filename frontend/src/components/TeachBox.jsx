import { useState } from "react";
import { addRule } from "../api";
import "./TeachBox.css";

/**
 * "Wrong answer? Teach the agent" - shown under every answer.
 *
 * The SQL can be perfectly valid and still use the wrong business definition
 * ("late" = 30 minutes, but the ops team means 45). The user types the rule,
 * it's saved for the current database (POST /rules), and the question runs
 * again. Every later question on this database gets the rule too.
 *
 * Props: question (the question that was answered), onRetry(question), disabled
 */
export default function TeachBox({ question, onRetry, disabled }) {
  const [open, setOpen] = useState(false);
  const [text, setText] = useState("");
  const [saving, setSaving] = useState(false);
  const [error, setError] = useState(null);

  async function handleSubmit(event) {
    event.preventDefault();
    setSaving(true);
    setError(null);
    try {
      await addRule(text.trim(), question);
      onRetry(question);           // re-renders the answer area, which also resets this box
    } catch (e) {
      setError(e.message);
      setSaving(false);
    }
  }

  if (!open) {
    return (
      <button className="teach-toggle" onClick={() => setOpen(true)} disabled={disabled}>
        ✎ Wrong answer? Teach the agent a rule
      </button>
    );
  }

  return (
    <form className="teach-box card" onSubmit={handleSubmit}>
      <label className="teach-box__label" htmlFor="teach-text">What should the agent know?</label>
      <p className="teach-box__hint">
        Write it as a business rule, not a one-off fix. It's saved for this database and used for every
        question from now on.
      </p>
      <textarea
        id="teach-text"
        rows={3}
        maxLength={500}
        value={text}
        onChange={(e) => setText(e.target.value)}
        placeholder="e.g. A delivery is late if it was delivered more than 45 minutes after the order was placed."
        autoFocus
      />
      {error && <p className="teach-box__error">{error}</p>}
      <div className="teach-box__actions">
        <button className="teach-box__submit" type="submit" disabled={saving || disabled || text.trim().length < 5}>
          {saving ? "Saving..." : "Save rule and ask again"}
        </button>
        <button type="button" className="teach-box__cancel" onClick={() => setOpen(false)} disabled={saving}>
          Cancel
        </button>
      </div>
    </form>
  );
}
