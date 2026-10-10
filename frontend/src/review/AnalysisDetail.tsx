import { AnnotationCompletion } from "../AnnotationCompletion";
import {
  useEffect,
  useMemo,
  useRef,
  useState,
  type CSSProperties,
} from "react";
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
  const [width, setWidth] = useState(38);
  const layout = useRef<HTMLDivElement>(null);
  const [annotating, setAnnotating] = useState<string>();
  const right = useRef<HTMLDivElement>(null);
  const [data, setData] = useState<ReviewData>();
  const [files, setFiles] = useState<WorkspaceFile[]>([]);
  const [error, setError] = useState("");
  const [active, setActive] = useState("M1");
  const [source, setSource] = useState<SourceTarget>();
  const [knowledge, setKnowledge] = useState<string>();
  const annotation = useAnnotation(
    id,
    annotating || "M1",
    annotator,
    !!annotating && !!data?.reviewable,
  );
  useEffect(() => {
    let ignore = false;
    setData(undefined);
    setError("");
    Promise.all([
      operation<ReviewData>("review_payload", { identifier: id }),
      operation<WorkspaceFile[]>("workspace_inventory", {
        identifier: id,
      }).catch(() => []),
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
  function select(task: string) {
    setActive(task);
    document
      .getElementById(`task-${task}`)
      ?.scrollIntoView({ block: "start", behavior: "smooth" });
  }
  const evidence = useMemo(
    () => ({
      files,
      onSource: (target: SourceTarget) => {
        setKnowledge(undefined);
        setSource(target);
      },
      onKnowledge: (passage: string) => {
        setSource(undefined);
        setKnowledge(passage);
      },
    }),
    [files],
  );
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

  const taskIndex = data.tasks.findIndex((t) => t.id === active);
  async function leave() {
    if (annotation.submitting || !(await annotation.flush())) return false;
    setAnnotating(undefined);
    return true;
  }
  async function submit() {
    if (await annotation.submit()) setAnnotating(undefined);
  }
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
        {["Review", "Diagnostics"].map((m) => (
          <button
            key={m}
            aria-pressed={mode === m}
            disabled={annotation.submitting}
            onClick={async () => {
              if (m === "Diagnostics" && !(await leave())) return;
              setMode(m);
            }}
          >
            {m}
          </button>
        ))}
        <button
          disabled={!files.length}
          title={!files.length ? "Source Data is unavailable." : undefined}
          onClick={() => evidence.onSource({ path: files[0]?.path || "" })}
        >
          Source Data
        </button>
        {data.reviewable && (
          <form
            className="annotator-controls"
            onSubmit={async (e) => {
              e.preventDefault();
              const name = identity.trim();
              if (
                name &&
                !annotation.submitting &&
                (await annotation.flush())
              ) {
                setAnnotating(undefined);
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
      </div>
      {data.reviewable && (
        <AnnotationCompletion
          analysis={id}
          annotator={annotator}
          revision={JSON.stringify(annotation.statuses)}
        />
      )}
      {annotating && annotation.state.startsWith("Save failed") && (
        <div role="alert" className="save-alert">
          Annotation could not be saved. Your pending changes remain on{" "}
          {annotating}.{" "}
          <button onClick={() => void annotation.flush()}>
            Retry pending save
          </button>
        </div>
      )}
      <nav className="task-nav" aria-label="Clinical tasks">
        {data.tasks.map((t) => (
          <button
            key={t.id}
            className={`${annotation.statuses[t.id] || "untouched"} ${annotating === t.id ? "annotating-task" : ""}`}
            aria-label={t.id}
            title={`${t.id}: ${annotation.statuses[t.id] || "untouched"}${annotating === t.id ? " · Annotating" : ""}${active === t.id ? " · Reading" : ""}`}
            aria-pressed={active === t.id}
            onClick={() => select(t.id)}
          >
            {t.id}
            <span aria-hidden="true" className="task-progress">
              {annotation.statuses[t.id] === "submitted"
                ? "✓"
                : annotation.statuses[t.id] === "draft"
                  ? "◐"
                  : "·"}
            </span>
            {annotating === t.id && (
              <span className="annotation-marker" aria-hidden="true">
                ✎
              </span>
            )}
          </button>
        ))}
      </nav>
      <div className="task-legend">
        <span>Green underline: reading</span>
        <span>Red border / ✎: annotating</span>
        <span>◐ Draft</span>
        <span>✓ Submitted</span>
        <span>· Untouched</span>
      </div>
      <div
        ref={layout}
        className="review-layout"
        style={
          {
            gridTemplateColumns: `minmax(220px, ${width}fr) 10px minmax(300px, ${100 - width}fr)`,
            "--evidence-width": `${width}%`,
          } as CSSProperties
        }
      >
        <section className="context-pane">
          <h2>Patient Context</h2>
          <Markdown text={data.context} />
        </section>
        <div
          className="splitter width-splitter"
          role="separator"
          aria-label="Patient Context and Report width"
          aria-orientation="vertical"
          tabIndex={0}
          aria-valuemin={25}
          aria-valuemax={65}
          aria-valuenow={width}
          onKeyDown={(e) => {
            if (["ArrowLeft", "ArrowRight"].includes(e.key)) {
              e.preventDefault();
              setWidth((w) =>
                Math.max(
                  25,
                  Math.min(65, w + (e.key === "ArrowLeft" ? -5 : 5)),
                ),
              );
            }
          }}
          onPointerDown={(e) => e.currentTarget.setPointerCapture(e.pointerId)}
          onPointerMove={(e) => {
            if (
              e.currentTarget.hasPointerCapture(e.pointerId) &&
              layout.current
            ) {
              const r = layout.current.getBoundingClientRect();
              setWidth(
                Math.max(
                  25,
                  Math.min(65, (100 * (e.clientX - r.left)) / r.width),
                ),
              );
            }
          }}
          onPointerUp={(e) =>
            e.currentTarget.releasePointerCapture(e.pointerId)
          }
        />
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
          <div className="report-frame">
            <section
              className="report-pane"
              aria-label="Complete Clinical Review Report"
            >
              <h2>Clinical Review Report</h2>
              {!data.reviewable ? (
                <p role="status">
                  {data.review_status?.message ??
                    "No completed, structurally valid report is available."}
                </p>
              ) : (
                data.report?.blocks.map((b, i) =>
                  b.kind === "task" ? (
                    <section
                      key={b.task_id}
                      id={`task-${b.task_id}`}
                      className={`task-section ${active === b.task_id ? "active-task" : ""}`}
                      tabIndex={0}
                      onClick={() => setActive(b.task_id!)}
                      onFocus={(event) => {
                        if (event.target === event.currentTarget)
                          setActive(b.task_id!);
                      }}
                    >
                      <h3>
                        {b.task_id} —{" "}
                        {data.tasks.find((t) => t.id === b.task_id)?.question}
                      </h3>
                      <Markdown text={b.markdown} {...evidence} />
                      {mode !== "Diagnostics" && (
                        <button
                          aria-label={`Annotate ${b.task_id}`}
                          className="annotate-task"
                          disabled={
                            !annotator || !!annotating || annotation.submitting
                          }
                          title={
                            annotating
                              ? `Leave or submit ${annotating} before starting another annotation`
                              : !annotator
                                ? "Enter your Annotator ID first"
                                : "Start annotation"
                          }
                          onClick={() => setAnnotating(b.task_id)}
                        >
                          Annotate
                        </button>
                      )}
                      {mode !== "Diagnostics" &&
                        annotating === b.task_id &&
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
                            leave={() => void leave()}
                            submit={() => void submit()}
                            busy={annotation.submitting}
                          />
                        )}
                    </section>
                  ) : (
                    <Markdown key={i} text={b.markdown} {...evidence} />
                  ),
                )
              )}
            </section>
            <footer
              className="report-navigation"
              aria-label="Report task navigation"
            >
              <button
                disabled={taskIndex <= 0}
                onClick={() => select(data.tasks[taskIndex - 1].id)}
              >
                Previous
              </button>
              <span>
                <strong>{active}</strong> ·{" "}
                {annotation.statuses[active] || "untouched"}
              </span>
              {annotating && (
                <button
                  className="return-annotation"
                  onClick={() => select(annotating)}
                >
                  Editing {annotating} ↗
                </button>
              )}
              <button
                disabled={taskIndex >= data.tasks.length - 1}
                onClick={() => select(data.tasks[taskIndex + 1].id)}
              >
                Next
              </button>
            </footer>
          </div>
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
    </div>
  );
}
