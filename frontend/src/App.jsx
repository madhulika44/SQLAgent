import { useCallback, useEffect, useState } from "react";
import { askQuestion, getConnection, getHealth } from "./api";
import ConnectionPanel from "./components/ConnectionPanel";
import HistorySidebar from "./components/HistorySidebar";
import InfoBar from "./components/InfoBar";
import LoadingSteps from "./components/LoadingSteps";
import MessageBox from "./components/MessageBox";
import QuestionBox from "./components/QuestionBox";
import ResultTabs from "./components/ResultTabs";
import SchemaPanel from "./components/SchemaPanel";
import StatusPill from "./components/StatusPill";
import TeachBox from "./components/TeachBox";

const HEALTH_CHECK_INTERVAL_MS = 30_000;
const MAX_HISTORY = 10;

/** Classify an answer for the history list: "ok", "declined" or "error". */
function statusOf(result) {
  if (!result || result.error) return "error";
  return result.sql ? "ok" : "declined";
}

/**
 * The top-level component. It owns the app's state and passes pieces of it
 * down to smaller components as props:
 *
 *   question   - text in the question box
 *   result     - the last POST /ask response (or null); answerId changes with each answer
 *   loading    - true while waiting for the backend
 *   askError   - set when the request itself failed (backend down, 422, ...)
 *   history    - last 10 questions, newest first (in memory: gone after a page reload)
 *   health     - last GET /health response; healthOffline = it couldn't be reached
 *   connection - GET /connection response: the database the agent is using now.
 *                connectionId changes on every switch, which resets the schema panel.
 */
export default function App() {
  const [question, setQuestion] = useState("");
  const [result, setResult] = useState(null);
  const [answerId, setAnswerId] = useState(0);
  const [loading, setLoading] = useState(false);
  const [askError, setAskError] = useState(null);
  const [history, setHistory] = useState([]);
  const [health, setHealth] = useState(null);
  const [healthOffline, setHealthOffline] = useState(false);
  const [schemaOpen, setSchemaOpen] = useState(false);
  const [connection, setConnection] = useState(null);
  const [connectionId, setConnectionId] = useState(0);
  const [connectionOpen, setConnectionOpen] = useState(false);
  // Stable functions so the panels' Escape-key listeners aren't re-created on every render.
  const closeSchema = useCallback(() => setSchemaOpen(false), []);
  const closeConnection = useCallback(() => setConnectionOpen(false), []);

  const checkHealth = useCallback(async () => {
    try {
      setHealth(await getHealth());
      setHealthOffline(false);
    } catch {
      setHealthOffline(true);
    }
  }, []);

  // Check /health on start-up and then every 30 seconds, so the pill turns
  // red if the backend is stopped mid-demo (and green again when it's back).
  useEffect(() => {
    checkHealth();
    const timer = setInterval(checkHealth, HEALTH_CHECK_INTERVAL_MS);
    return () => clearInterval(timer);
  }, [checkHealth]);

  // Which database is in use. Re-read when the backend comes back online
  // (a restarted backend is back on the demo database).
  useEffect(() => {
    if (healthOffline) return;
    getConnection().then(setConnection).catch(() => setConnection(null));
  }, [healthOffline]);

  /** After switching databases: old answers and history belong to the old database. */
  function handleConnected(info) {
    setConnection(info);
    setConnectionId((id) => id + 1);
    setConnectionOpen(false);
    setResult(null);
    setAskError(null);
    setQuestion("");
    setHistory([]);
    checkHealth();
  }

  function addToHistory(text, status) {
    setHistory((previous) => {
      // Asking the same question again moves it to the top instead of duplicating it.
      const others = previous.filter((item) => item.question !== text);
      return [{ question: text, status }, ...others].slice(0, MAX_HISTORY);
    });
  }

  // useCallback keeps the same function between renders, so child components
  // that receive it as a prop don't see a "new" function every time.
  const handleAsk = useCallback(async (text) => {
    setQuestion(text);
    setLoading(true);
    setAskError(null);
    setResult(null);
    try {
      const answer = await askQuestion(text);
      setResult(answer);
      setAnswerId((id) => id + 1);
      addToHistory(text, statusOf(answer));
    } catch (error) {
      setAskError(error.message);
      addToHistory(text, "error");
    } finally {
      setLoading(false); // runs whether the request succeeded or failed
    }
  }, []);

  return (
    <div className="app">
      <header className="app-header">
        <h1 className="app-title">
          SQL Agent <span>- {!connection || connection.is_default ? "Food Delivery Analytics" : connection.database}</span>
        </h1>
        <div className="app-header-actions">
          <StatusPill health={health} offline={healthOffline} />
          <button className="header-button" onClick={() => setConnectionOpen(true)}
                  title="Choose which database the agent queries">
            🗄 {connection ? connection.database : "Database"}
          </button>
          <button className="header-button" onClick={() => setSchemaOpen(true)}>
            ☰ Schema
          </button>
        </div>
      </header>

      {/* key: a new connection remounts the panel, so it loads the new database's schema. */}
      <SchemaPanel key={connectionId} open={schemaOpen} onClose={closeSchema} />
      <ConnectionPanel open={connectionOpen} onClose={closeConnection} connection={connection}
                       onConnected={handleConnected} />

      <aside className="app-sidebar">
        <HistorySidebar history={history} onSelect={handleAsk} disabled={loading} />
      </aside>

      <main className="app-main">
        <QuestionBox value={question} onChange={setQuestion} onSubmit={handleAsk} loading={loading} />

        {loading && <LoadingSteps />}

        {askError && (
          <MessageBox variant="error" title="Could not get an answer">
            {askError}
          </MessageBox>
        )}

        {result && <ResultView key={answerId} result={result} onRetry={handleAsk} loading={loading} />}

        {!loading && !result && !askError && (
          <div className="empty-state">
            <h2>
              {!connection || connection.is_default
                ? "Ask anything about orders, restaurants, riders or customers"
                : `Ask anything about ${connection.database}`}
            </h2>
            <p>Type a question above. The agent writes the SQL,
              runs it on SQL Server and shows you the answer.</p>
          </div>
        )}
      </main>
    </div>
  );
}

/** Everything shown for one /ask response. onRetry asks the same question again (after teaching a rule). */
function ResultView({ result, onRetry, loading }) {
  const declined = !result.error && !result.sql;

  return (
    <>
      <InfoBar result={result} />

      {result.error && (
        <MessageBox variant="error" title="The agent could not answer this question">
          {result.error}
          {"\n"}The Agent Trace tab shows each step it tried.
        </MessageBox>
      )}

      {declined && (
        <MessageBox variant="info" title="No query was run">
          {result.explanation || "The agent decided this question can't be answered from the database."}
        </MessageBox>
      )}

      {result.assumptions?.length > 0 && (
        <MessageBox variant="warning" title="The agent made assumptions">
          {result.assumptions.map((a) => `• ${a}`).join("\n")}
          {"\n"}If your business defines it differently, teach the agent the rule below and it will use it from now on.
        </MessageBox>
      )}

      <ResultTabs result={result} />

      <TeachBox question={result.question} onRetry={onRetry} disabled={loading} />
    </>
  );
}
