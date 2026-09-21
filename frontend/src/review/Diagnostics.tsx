import { useEffect, useState } from "react";
import { operation } from "../api";
import { Markdown } from "./Markdown";
import type { SourceTarget, WorkspaceFile } from "./types";
type Obj = Record<string, unknown>;
type Index = {
  engine: string;
  attempts: (Obj & { attempt: number; status: string })[];
};
type Trace = {
  engine: string;
  available: boolean;
  metadata: Obj;
  trace?: Obj;
  trajectory?: { messages: Obj[]; info: Obj };
  searches?: Obj[];
};
const label = (key: string) =>
  key === "reasoning_content"
    ? "Provider-returned reasoning"
    : key.replaceAll("_", " ");
function Values({
  value,
  ...evidence
}: {
  value: unknown;
  files: WorkspaceFile[];
  onSource: (t: SourceTarget) => void;
  onKnowledge: (id: string) => void;
}) {
  if (typeof value === "string") return <Markdown text={value} {...evidence} />;
  if (value === null || typeof value !== "object")
    return <span>{String(value ?? "Not retained")}</span>;
  return (
    <div className="trace-values">
      {Object.entries(value).map(([k, v]) => (
        <details
          key={k}
          open={[
            "status",
            "requested",
            "queries",
            "policy",
            "finish_reason",
            "error_code",
          ].includes(k)}
        >
          <summary>{label(k)}</summary>
          <Values value={v} {...evidence} />
        </details>
      ))}
    </div>
  );
}
function category(m: Obj) {
  const text = JSON.stringify(m);
  if (
    /error|failed|FormatError|truncated/i.test(
      String((m.extra as Obj)?.interrupt_type || "") +
        String((m.extra as Obj)?.exit_status || ""),
    )
  )
    return "Error";
  if (/search_clinical_knowledge/.test(text)) return "Search";
  if (m.role === "system" || m.role === "user") return "Prompt";
  if (m.role === "tool") return "Tool";
  return "Model";
}
export function Diagnostics({
  id,
  task,
  engine,
  ...evidence
}: {
  id: string;
  task: string;
  engine: string;
  files: WorkspaceFile[];
  onSource: (t: SourceTarget) => void;
  onKnowledge: (id: string) => void;
}) {
  const [index, setIndex] = useState<Index>();
  const [attempt, setAttempt] = useState<number>();
  const [trace, setTrace] = useState<Trace>();
  const [error, setError] = useState("");
  const [filter, setFilter] = useState("All");
  const [query, setQuery] = useState("");
  useEffect(() => {
    let ignore = false;
    operation<Index>("diagnostics_index", { identifier: id })
      .then((v) => {
        if (!ignore) {
          setIndex(v);
          setAttempt(v.attempts.at(-1)?.attempt);
        }
      })
      .catch(() => {
        if (!ignore) setError("Diagnostics unavailable.");
      });
    return () => {
      ignore = true;
    };
  }, [id]);
  const selectedTask = engine === "llm" ? task : undefined;
  useEffect(() => {
    let ignore = false;
    setTrace(undefined);
    if (!attempt) return;
    setError("");
    operation<Trace>("diagnostics_trace", {
      identifier: id,
      attempt,
      task_id: selectedTask,
    })
      .then((v) => {
        if (!ignore) setTrace(v);
      })
      .catch(() => {
        if (!ignore)
          setError("This attempt’s diagnostic artifacts are unavailable.");
      });
    return () => {
      ignore = true;
    };
  }, [id, attempt, selectedTask]);
  const messages = trace?.trajectory?.messages || [];
  return (
    <section className="diagnostics-pane" aria-label="Execution diagnostics">
      <header>
        <h2>Diagnostics · {engine === "llm" ? task : "Case trajectory"}</h2>
        <label>
          Attempt
          <select
            value={attempt ?? ""}
            onChange={(e) => setAttempt(Number(e.target.value))}
          >
            {index?.attempts.map((a) => (
              <option key={a.attempt} value={a.attempt}>
                {a.attempt} · {a.status}
              </option>
            ))}
          </select>
        </label>
      </header>
      {error && <p role="alert">{error}</p>}
      {index?.attempts.length === 0 && <p>No attempt artifacts available.</p>}
      {!trace && attempt && !error && <p>Loading trace…</p>}
      {trace && (
        <>
          <p>
            {String(trace.metadata.status)} · {String(trace.metadata.integrity)}
          </p>
          <details>
            <summary>Attempt timing, usage and validation</summary>
            <Values value={trace.metadata} {...evidence} />
          </details>
          {!trace.available ? (
            <p>No retained trace is available for this selection.</p>
          ) : engine === "llm" ? (
            <div data-testid="llm-trace">
              <Values value={trace.trace} {...evidence} />
            </div>
          ) : (
            <>
              <div className="trace-controls">
                <label>
                  Event type
                  <select
                    value={filter}
                    onChange={(e) => setFilter(e.target.value)}
                  >
                    {["All", "Model", "Tool", "Search", "Error", "Prompt"].map(
                      (v) => (
                        <option key={v}>{v}</option>
                      ),
                    )}
                  </select>
                </label>
                <label>
                  Search trajectory
                  <input
                    value={query}
                    onChange={(e) => setQuery(e.target.value)}
                  />
                </label>
              </div>
              <details>
                <summary>Agent usage and termination</summary>
                <Values value={trace.trajectory?.info} {...evidence} />
              </details>
              {messages
                .map((m, i) => ({ m, i, kind: category(m) }))
                .filter(
                  ({ m, kind }) =>
                    (filter === "All" || filter === kind) &&
                    JSON.stringify(m)
                      .toLowerCase()
                      .includes(query.toLowerCase()),
                )
                .map(({ m, i, kind }) => (
                  <details className="trace-event" key={i}>
                    <summary>
                      {i + 1} · {kind} · {String(m.role || "event")}
                    </summary>
                    <Values value={m} {...evidence} />
                  </details>
                ))}
              {(filter === "All" || filter === "Search") &&
                (trace.searches || [])
                  .filter((s) =>
                    JSON.stringify(s)
                      .toLowerCase()
                      .includes(query.toLowerCase()),
                  )
                  .map((s, i) => (
                    <details key={`s${i}`}>
                      <summary>Search record {i + 1}</summary>
                      <Values value={s} {...evidence} />
                    </details>
                  ))}
            </>
          )}
        </>
      )}
    </section>
  );
}
