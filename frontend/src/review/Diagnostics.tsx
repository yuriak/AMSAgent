import { useEffect, useState } from "react";
import { operation } from "../api";
import { Markdown } from "./Markdown";
import type { SourceTarget, WorkspaceFile } from "./types";
type Obj = Record<string, unknown>;
type Index = {
  engine: string;
  previous_analyses?: { id: string; status: string }[];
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
type Evidence = {
  files: WorkspaceFile[];
  onSource: (t: SourceTarget) => void;
  onKnowledge: (id: string) => void;
};
const obj = (v: unknown): Obj =>
  v && typeof v === "object" && !Array.isArray(v) ? (v as Obj) : {};
const rows = (v: unknown): Obj[] => (Array.isArray(v) ? v.map(obj) : []);
const text = (v: unknown) =>
  typeof v === "string" ? v : (JSON.stringify(v, null, 2) ?? "Not retained");
const label = (k: string) => k.replaceAll("_", " ");
function Facts({ value }: { value: unknown }) {
  const pairs = Object.entries(obj(value))
    .filter(
      ([k]) =>
        ![
          "reasoning_content",
          "partial_content",
          "content",
          "thinking_blocks",
        ].includes(k),
    )
    .flatMap(([k, v]) =>
      v !== null && typeof v === "object"
        ? Object.entries(obj(v))
            .filter(([, x]) => x === null || typeof x !== "object")
            .map(([n, x]) => [`${label(k)} · ${label(n)}`, x])
        : [[label(k), v]],
    );
  return (
    <dl className="diagnostic-facts">
      {pairs.map(([k, v], i) => (
        <div key={i}>
          <dt>{String(k)}</dt>
          <dd>{text(v)}</dd>
        </div>
      ))}
    </dl>
  );
}
function Content({
  title,
  value,
  code = false,
  evidence,
}: {
  title: string;
  value: unknown;
  code?: boolean;
  evidence: Evidence;
}) {
  if (value === undefined || value === null || value === "") return null;
  const content = text(value);
  const body = code ? (
    <pre className="diagnostic-code">{content}</pre>
  ) : (
    <Markdown text={content} {...evidence} />
  );
  return content.length > 1800 ? (
    <details className="diagnostic-long">
      <summary>
        {title} · {content.length.toLocaleString()} characters
      </summary>
      {body}
    </details>
  ) : (
    <section className="diagnostic-content">
      <h4>{title}</h4>
      {body}
    </section>
  );
}
function Raw({ value }: { value: unknown }) {
  return (
    <details className="diagnostic-raw">
      <summary>Raw event JSON</summary>
      <pre>{text(value)}</pre>
    </details>
  );
}
export function eventMatches(m: Obj, filter: string) {
  const extra = obj(m.extra);
  const returncode = Number(extra.returncode ?? 0);
  const error =
    (Number.isFinite(returncode) && returncode !== 0) ||
    !!extra.exception_info ||
    !!extra.has_error ||
    /error|failed|truncated/i.test(
      String(extra.interrupt_type || "") + String(extra.exit_status || ""),
    );
  if (filter === "All") return true;
  if (filter === "Error") return error;
  if (filter === "Search")
    return /search_clinical_knowledge/.test(JSON.stringify(m));
  if (filter === "Tool") return m.role === "tool";
  if (filter === "Model") return m.role === "assistant";
  return m.role === "system" || m.role === "user";
}
function Calls({ calls, evidence }: { calls: unknown; evidence: Evidence }) {
  return (
    <>
      {rows(calls).map((call, i) => (
        <article className="diagnostic-card" key={i}>
          <h4>Model call {i + 1}</h4>
          <Facts value={call} />
          <Content
            title="Provider-returned reasoning"
            value={call.reasoning_content}
            evidence={evidence}
          />
          <Content
            title="Partial response"
            value={call.partial_content}
            evidence={evidence}
          />
          <Raw value={call} />
        </article>
      ))}
    </>
  );
}
function AgentMetrics({ calls }: { calls: unknown }) {
  const values = rows(calls);
  if (!values.length) return null;
  return (
    <div className="agent-metrics">
      <table aria-label="Agent model-call metrics">
        <thead>
          <tr>
            {[
              "Call",
              "Status",
              "Seconds",
              "Input tokens",
              "Output tokens",
              "Finish reason",
              "Error",
            ].map((h) => (
              <th key={h}>{h}</th>
            ))}
          </tr>
        </thead>
        <tbody>
          {values.map((v, i) => (
            <tr key={i}>
              <td>{i + 1}</td>
              {[
                "status",
                "elapsed_seconds",
                "input_tokens",
                "output_tokens",
                "finish_reason",
                "error_code",
              ].map((k) => (
                <td key={k}>
                  {typeof v[k] === "number" && k === "elapsed_seconds"
                    ? Number(v[k]).toFixed(2)
                    : text(v[k] ?? "—")}
                </td>
              ))}
            </tr>
          ))}
        </tbody>
      </table>
    </div>
  );
}
function LlmTrace({ trace, evidence }: { trace: Obj; evidence: Evidence }) {
  const retrieval = obj(trace.retrieval);
  const filter = obj(retrieval.filter);
  return (
    <div data-testid="llm-trace" className="llm-stages">
      <section className="diagnostic-card">
        <h3>Preliminary Assessment</h3>
        <Content
          title="Assessment"
          value={trace.preliminary_assessment ?? "Not retained for this task."}
          evidence={evidence}
        />
      </section>
      <section className="diagnostic-card">
        <h3>Retrieval decision / queries</h3>
        <Facts
          value={{ requested: retrieval.requested, status: retrieval.status }}
        />
        <Content
          title="Queries"
          value={retrieval.queries}
          code
          evidence={evidence}
        />
        {rows(retrieval.per_query).map((r, i) => (
          <div key={i}>
            <Facts value={r} />
            <Raw value={r} />
          </div>
        ))}
      </section>
      <section className="diagnostic-card">
        <h3>Relevance filtering</h3>
        <Facts value={filter} />
        <Content
          title="Decisions"
          value={filter.judgments ?? filter.decisions ?? filter.results}
          code
          evidence={evidence}
        />
        <Content
          title="Filter attempts"
          value={filter.attempts}
          code
          evidence={evidence}
        />
        <Raw value={filter} />
      </section>
      <section className="diagnostic-card">
        <h3>Accepted Clinical Knowledge</h3>
        {rows(retrieval.results).length ? (
          rows(retrieval.results).map((result, i) => {
            const hit = obj(result.passage ?? result);
            return (
              <section className="knowledge-hit" key={i}>
                <Facts
                  value={{
                    passage_id: hit.passage_id,
                    document: hit.document_title,
                    section: Array.isArray(hit.section_path)
                      ? hit.section_path.join(" › ")
                      : hit.section_path,
                  }}
                />
                {typeof hit.passage_id === "string" && (
                  <button
                    onClick={() => evidence.onKnowledge(String(hit.passage_id))}
                  >
                    {hit.passage_id}
                  </button>
                )}
                <Content title="Passage" value={hit.text} evidence={evidence} />
                <Raw value={hit} />
              </section>
            );
          })
        ) : (
          <p>No accepted passages retained.</p>
        )}
      </section>
      <section className="diagnostic-card">
        <h3>Final Generation</h3>
        <Content
          title="Answer"
          value={trace.final_answer}
          evidence={evidence}
        />
      </section>
      <section className="diagnostic-card">
        <h3>Retries / failures</h3>
        <Facts
          value={{
            final_attempts: trace.final_attempts,
            error: trace.error,
            failure_code: trace.failure_code,
          }}
        />
        <Content
          title="Preliminary attempts"
          value={trace.preliminary_attempts}
          code
          evidence={evidence}
        />
      </section>
      <section className="diagnostic-card">
        <h3>Model calls · latency, tokens and finish reason</h3>
        <Calls calls={trace.model_calls} evidence={evidence} />
      </section>
      <Raw value={trace} />
    </div>
  );
}
function AgentEvent({
  message: m,
  index,
  messages,
  evidence,
}: {
  message: Obj;
  index: number;
  messages: Obj[];
  evidence: Evidence;
}) {
  const extra = obj(m.extra);
  const role = String(m.role || "event");
  const error = eventMatches(m, "Error");
  const calls = rows(m.tool_calls);
  const related = messages
    .slice(0, index)
    .flatMap((v) => rows(v.tool_calls))
    .find((c) => c.id === m.tool_call_id);
  return (
    <article
      className={`trace-event diagnostic-card role-${role}${error ? " has-error" : ""}`}
    >
      <header>
        <h3>
          {index + 1} ·{" "}
          {role === "assistant" ? "Model" : role === "tool" ? "Tool" : "Prompt"}{" "}
          · {role}
        </h3>
        <span className={error ? "error-badge" : "event-badge"}>
          {error ? "Error · " : ""}
          {role === "tool"
            ? `return ${extra.returncode ?? "not retained"}`
            : role}
        </span>
      </header>
      <Facts value={extra} />
      <Content
        title="Provider-returned reasoning"
        value={m.reasoning_content ?? m.thinking_blocks}
        evidence={evidence}
      />
      <Content
        title={
          role === "tool"
            ? "Tool output"
            : role === "assistant"
              ? "Assistant content"
              : "Prompt / environment message"
        }
        value={m.content}
        code={role === "tool"}
        evidence={evidence}
      />
      {[...calls, ...(related ? [related] : [])].map((c, i) => (
        <section className="tool-call" key={i}>
          <h4>{String(obj(c.function).name || "Tool call")}</h4>
          <Content
            title="Tool input / command"
            value={(() => {
              const a = obj(c.function).arguments;
              try {
                return JSON.parse(String(a));
              } catch {
                return a;
              }
            })()}
            code
            evidence={evidence}
          />
        </section>
      ))}
      <Content title="Actions" value={extra.actions} code evidence={evidence} />
      <div className="trajectory-links">
        {evidence.files
          .filter((f) => JSON.stringify(m).includes(f.path))
          .map((f) => (
            <button
              key={f.path}
              onClick={() => evidence.onSource({ path: f.path })}
            >
              {f.path}
            </button>
          ))}
      </div>
      <Raw value={m} />
    </article>
  );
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
  const [execution, setExecution] = useState(id);
  const [history, setHistory] = useState<{ id: string; status: string }[]>([]);
  useEffect(() => {
    setExecution(id);
    setHistory([]);
  }, [id]);
  const [index, setIndex] = useState<Index>();
  const [attempt, setAttempt] = useState<number>();
  const [trace, setTrace] = useState<Trace>();
  const [error, setError] = useState("");
  const [filter, setFilter] = useState("All");
  const [query, setQuery] = useState("");
  useEffect(() => {
    let ignore = false;
    operation<Index>("diagnostics_index", { identifier: execution })
      .then((v) => {
        if (!ignore) {
          setIndex(v);
          if (execution === id) setHistory(v.previous_analyses || []);
          setAttempt(v.attempts.at(-1)?.attempt);
        }
      })
      .catch(() => {
        if (!ignore) setError("Diagnostics unavailable.");
      });
    return () => {
      ignore = true;
    };
  }, [id, execution]);
  const selectedTask = engine === "llm" ? task : undefined;
  useEffect(() => {
    let ignore = false;
    setTrace(undefined);
    if (!attempt) return;
    setError("");
    operation<Trace>("diagnostics_trace", {
      identifier: execution,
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
  }, [execution, attempt, selectedTask]);
  const messages = trace?.trajectory?.messages || [];
  return (
    <section className="diagnostics-pane" aria-label="Execution diagnostics">
      <header>
        <h2>Diagnostics · {engine === "llm" ? task : "Case trajectory"}</h2>
        {history.length > 0 && (
          <label>
            Execution
            <select
              aria-label="Execution"
              value={execution}
              onChange={(e) => {
                setAttempt(undefined);
                setTrace(undefined);
                setError("");
                setExecution(e.target.value);
              }}
            >
              <option value={id}>Selected report</option>
              {history.map((h, i) => (
                <option key={h.id} value={h.id}>
                  Previous execution {i + 1} · {h.status}
                </option>
              ))}
            </select>
          </label>
        )}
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
          <Facts value={trace.metadata} />
          {!trace.available ? (
            <p>No retained trace is available for this selection.</p>
          ) : engine === "llm" ? (
            <LlmTrace trace={trace.trace || {}} evidence={evidence} />
          ) : (
            <>
              <div className="trace-controls">
                <nav aria-label="Event type">
                  {["All", "Model", "Tool", "Search", "Error", "Prompt"].map(
                    (v) => (
                      <button
                        key={v}
                        aria-pressed={filter === v}
                        onClick={() => setFilter(v)}
                      >
                        {v}
                      </button>
                    ),
                  )}
                </nav>
                <label>
                  Search trajectory
                  <input
                    value={query}
                    onChange={(e) => setQuery(e.target.value)}
                  />
                </label>
              </div>
              <section className="diagnostic-card">
                <h3>Agent usage and termination</h3>
                <Facts value={trace.trajectory?.info} />
                <AgentMetrics calls={trace.trajectory?.info.model_calls} />
              </section>
              {messages
                .map((m, i) => ({ m, i }))
                .filter(
                  ({ m }) =>
                    eventMatches(m, filter) &&
                    JSON.stringify(m)
                      .toLowerCase()
                      .includes(query.toLowerCase()),
                )
                .map(({ m, i }) => (
                  <AgentEvent
                    key={i}
                    message={m}
                    index={i}
                    messages={messages}
                    evidence={evidence}
                  />
                ))}
              {(filter === "All" || filter === "Search") &&
                (trace.searches || [])
                  .filter((s) =>
                    JSON.stringify(s)
                      .toLowerCase()
                      .includes(query.toLowerCase()),
                  )
                  .map((s, i) => (
                    <article className="diagnostic-card" key={`s${i}`}>
                      <h3>Search record {i + 1}</h3>
                      <Facts value={s} />
                      <Content
                        title="Search results"
                        value={s.results ?? s.hits}
                        code
                        evidence={evidence}
                      />
                      <Raw value={s} />
                    </article>
                  ))}
            </>
          )}
        </>
      )}
    </section>
  );
}
