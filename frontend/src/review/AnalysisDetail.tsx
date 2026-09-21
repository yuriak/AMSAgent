import { useEffect, useRef, useState } from "react";
import { caseLabel, operation } from "../api";
import { Badge, date } from "../components";
import { Markdown } from "./Markdown";
import { SourceDrawer, KnowledgeView } from "./Evidence";
import type { ReviewData, SourceTarget, WorkspaceFile } from "./types";
import { AnnotationForm, useAnnotation } from "./Annotation";
import { Diagnostics } from "./Diagnostics";
import "./review.css";
export function AnalysisDetail({ id }: { id: string }) {
  const [mode, setMode] = useState("Review");
  const [annotator, setAnnotator] = useState(
    () => localStorage.getItem("amsagent.annotator") || "",
  );
  const [identity, setIdentity] = useState(annotator);
  const [split, setSplit] = useState(55);
  const right = useRef<HTMLDivElement>(null);
  const [data, setData] = useState<ReviewData>();
  const [files, setFiles] = useState<WorkspaceFile[]>([]);
  const [error, setError] = useState("");
  const [active, setActive] = useState("M1");
  const [source, setSource] = useState<SourceTarget>();
  const [knowledge, setKnowledge] = useState<string>();
  const annotation = useAnnotation(
    id,
    active,
    annotator,
    mode === "Annotate" && !!data?.reviewable,
  );
  useEffect(() => {
    let ignore = false;
    setData(undefined);
    setError("");
    Promise.all([
      operation<ReviewData>("review_payload", { identifier: id }),
      operation<WorkspaceFile[]>("workspace_inventory", { identifier: id }),
    ])
      .then(([d, f]) => {
        if (!ignore) {
          setData(d);
          setFiles(f);
        }
      })
      .catch(() => {
        if (!ignore) setError("Analysis artifacts are unavailable.");
      });
    return () => {
      ignore = true;
    };
  }, [id]);
  async function select(task: string) {
    if (!(await annotation.flush())) return;
    setActive(task);
    document
      .getElementById(`task-${task}`)
      ?.scrollIntoView({ block: "start", behavior: "smooth" });
  }
  if (error)
    return (
      <main>
        <a href="#analyses">Back to Analyses</a>
        <p role="alert">{error}</p>
      </main>
    );
  if (!data)
    return (
      <main>
        <p>Loading analysis…</p>
      </main>
    );
  const evidence = { files, onSource: setSource, onKnowledge: setKnowledge };
  return (
    <div className="detail-shell">
      <header className="review-header">
        <a href="#analyses">← Analyses</a>
        <h1>{caseLabel(data.case)}</h1>
        <span>
          {data.analysis.engine === "llm"
            ? "LLM Reasoning"
            : "Agentic Reasoning"}{" "}
          · {data.analysis.endpoint_name} · {data.analysis.model}
        </span>
        <Badge value={data.analysis.status} />
        <small>Review time: {date(data.case.review_time)}</small>
        <label>
          Same-case Analysis
          <select
            value={id}
            onChange={(e) => {
              location.hash = `/analyses/${e.target.value}`;
            }}
          >
            {data.related.map((a) => (
              <option key={a.id} value={a.id}>
                {a.engine} · {a.model} · {a.id.slice(0, 8)}
              </option>
            ))}
          </select>
        </label>
      </header>
      <div className="review-controls">
        {["Review", "Annotate", "Diagnostics"].map((m) => (
          <button
            key={m}
            aria-pressed={mode === m}
            disabled={m === "Annotate" && !data.reviewable}
            onClick={async () => {
              if (await annotation.flush()) setMode(m);
            }}
          >
            {m}
          </button>
        ))}
        <button onClick={() => setSource({ path: files[0]?.path || "" })}>
          Source Data
        </button>
      </div>
      {mode === "Annotate" && annotation.state.startsWith("Save failed") && (
        <div role="alert" className="save-alert">
          Annotation could not be saved. Your pending changes remain on {active}
          .{" "}
          <button onClick={() => void annotation.flush()}>
            Retry pending save
          </button>
        </div>
      )}
      {mode === "Annotate" && (
        <form
          className="annotator-controls"
          onSubmit={async (e) => {
            e.preventDefault();
            const name = identity.trim();
            if (name && (await annotation.flush())) {
              localStorage.setItem("amsagent.annotator", name);
              setAnnotator(name);
            }
          }}
        >
          <label>
            Annotator ID
            <input
              required
              maxLength={100}
              value={identity}
              onChange={(e) => setIdentity(e.target.value)}
            />
          </label>
          <button>Use annotator ID</button>
          <span>
            {annotator
              ? `Saving as ${annotator}`
              : "Enter your annotator ID to begin."}
          </span>
        </form>
      )}
      <nav className="task-nav" aria-label="Clinical tasks">
        {data.tasks.map((t) => (
          <button
            key={t.id}
            className={
              mode === "Annotate" ? annotation.statuses[t.id] : undefined
            }
            title={
              mode === "Annotate"
                ? `${t.id}: ${annotation.statuses[t.id] || "untouched"}`
                : t.id
            }
            aria-pressed={active === t.id}
            onClick={() => select(t.id)}
          >
            {t.id}
          </button>
        ))}
      </nav>
      <div className="review-layout">
        <section className="context-pane">
          <h2>Patient Context</h2>
          <Markdown text={data.context} />
        </section>
        <div
          ref={right}
          className={`review-right ${mode === "Diagnostics" ? "with-diagnostics" : ""}`}
          style={
            mode === "Diagnostics"
              ? {
                  gridTemplateRows: `minmax(100px, ${split}fr) 10px minmax(100px, ${100 - split}fr)`,
                }
              : undefined
          }
        >
          <section
            className="report-pane"
            aria-label="Complete Clinical Review Report"
          >
            <h2>Clinical Review Report</h2>
            {!data.reviewable ? (
              <p>No completed, structurally valid report is available.</p>
            ) : (
              data.report?.blocks.map((b, i) =>
                b.kind === "task" ? (
                  <section
                    key={b.task_id}
                    id={`task-${b.task_id}`}
                    className={`task-section ${active === b.task_id ? "active-task" : ""}`}
                  >
                    <h3>
                      {b.task_id} —{" "}
                      {data.tasks.find((t) => t.id === b.task_id)?.question}
                    </h3>
                    <Markdown text={b.markdown} {...evidence} />
                    {mode === "Annotate" &&
                      active === b.task_id &&
                      annotator && (
                        <AnnotationForm
                          record={
                            annotation.record?.task_id === b.task_id
                              ? annotation.record
                              : undefined
                          }
                          state={annotation.state}
                          update={annotation.update}
                          retry={() => void annotation.flush()}
                        />
                      )}
                  </section>
                ) : (
                  <Markdown key={i} text={b.markdown} {...evidence} />
                ),
              )
            )}
          </section>
          {mode === "Diagnostics" && (
            <>
              <div
                className="splitter"
                role="separator"
                aria-label="Report and diagnostics height"
                aria-orientation="horizontal"
                tabIndex={0}
                aria-valuemin={20}
                aria-valuemax={80}
                aria-valuenow={split}
                onKeyDown={(e) => {
                  if (e.key === "ArrowUp" || e.key === "ArrowDown") {
                    e.preventDefault();
                    setSplit((s) =>
                      Math.max(
                        20,
                        Math.min(80, s + (e.key === "ArrowUp" ? -5 : 5)),
                      ),
                    );
                  }
                }}
                onPointerDown={(e) => {
                  e.currentTarget.setPointerCapture(e.pointerId);
                }}
                onPointerMove={(e) => {
                  if (
                    e.currentTarget.hasPointerCapture(e.pointerId) &&
                    right.current
                  ) {
                    const r = right.current.getBoundingClientRect();
                    setSplit(
                      Math.max(
                        20,
                        Math.min(80, (100 * (e.clientY - r.top)) / r.height),
                      ),
                    );
                  }
                }}
                onPointerUp={(e) =>
                  e.currentTarget.releasePointerCapture(e.pointerId)
                }
              />
              <Diagnostics
                id={id}
                task={active}
                engine={data.analysis.engine}
                {...evidence}
              />
            </>
          )}
        </div>
      </div>
      {source && (
        <SourceDrawer
          key={JSON.stringify(source)}
          id={id}
          files={files}
          target={source}
          onClose={() => setSource(undefined)}
        />
      )}{" "}
      {knowledge && (
        <KnowledgeView
          key={knowledge}
          id={id}
          passage={knowledge}
          onClose={() => setKnowledge(undefined)}
        />
      )}
    </div>
  );
}
