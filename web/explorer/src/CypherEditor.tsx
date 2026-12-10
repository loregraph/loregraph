import { useEffect, useRef, useState, type FormEvent } from "react";
import { api, type GraphNetwork, type GraphQuery } from "./api";

type CypherEditorProps = {
  busy: boolean;
  setBusy: (busy: boolean) => void;
  onResult: (result: GraphNetwork) => void;
};

export function CypherEditor({ busy, setBusy, onResult }: CypherEditorProps) {
  const [statement, setStatement] = useState("MATCH (r:LearningRevision)-[edge:APPLIES_TO]->(m:Module)\nRETURN r, edge, m");
  const [error, setError] = useState("");
  const pending = useRef<AbortController | null>(null);

  useEffect(() => () => pending.current?.abort(), []);

  async function run(event: FormEvent<HTMLFormElement>) {
    // Keep the graph and the editor on screen while submitting the query.
    event.preventDefault();
    if (pending.current) return;
    const controller = new AbortController();
    pending.current = controller;
    setBusy(true);
    setError("");
    try {
      const query: GraphQuery = { statement };
      const result = await api<GraphNetwork>("/graph/query", controller.signal, {
        method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify(query),
      });
      if (!controller.signal.aborted) onResult(result);
    } catch (error) {
      if (!controller.signal.aborted) {
        setError(error instanceof Error ? error.message : "Could not run the query.");
      }
    } finally {
      pending.current = null;
      if (!controller.signal.aborted) setBusy(false);
    }
  }

  return <form className="panel cypher-editor" onSubmit={run}>
    <label>Read-only Cypher
      <textarea value={statement} onChange={(event) => setStatement(event.target.value)}
        rows={2} maxLength={8192} spellCheck={false} readOnly={busy} required />
    </label>
    <div className="actions-row">
      <button className="primary" disabled={!statement.trim()} aria-disabled={busy} aria-busy={busy}>{busy ? "Running..." : "Run"}</button>
      <span className="muted">Return nodes, relationships, or paths.</span>
    </div>
    {error && <p className="error" role="alert">{error}</p>}
  </form>;
}
