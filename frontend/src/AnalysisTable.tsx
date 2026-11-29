import { Fragment, useState } from "react";
import { AnnotationCompletion } from "./AnnotationCompletion";
import type { Analysis } from "./api";
import { Badge, date, duration } from "./components";
export function AnalysisTable({
  rows,
  caseName,
  openDetail,
  busy,
  cancel,
  retry,
  runAgain,
}: {
  rows: Analysis[];
  caseName: (id: string) => string;
  openDetail: (kind: "Case" | "Analysis", id: string) => Promise<void>;
  busy: boolean;
  cancel: (id: string) => void;
  retry: (id: string) => void;
  runAgain: (a: Analysis) => void;
}) {
  const [annotator, setAnnotator] = useState(
    () => localStorage.getItem("amsagent.annotator") || "",
  );
  const [collapsed, setCollapsed] = useState<Set<string>>(new Set());
  const groups = new Map<string, Analysis[]>();
  for (const row of rows)
    groups.set(row.case_id, [...(groups.get(row.case_id) || []), row]);
  return (
    <div className="table-wrap">
      <label>
        Reviewer ID{" "}
        <input
          aria-label="Analysis list Reviewer ID"
          value={annotator}
          onChange={(e) => {
            setAnnotator(e.target.value);
            localStorage.setItem("amsagent.annotator", e.target.value);
          }}
        />
      </label>
      <table>
        <thead>
          <tr>
            <th>Case</th>
            <th>Engine / Endpoint</th>
            <th>Status</th>
            <th>Created</th>
            <th>Started / Duration</th>
            <th>Actions</th>
            <th>Clinical Assessment</th>
          </tr>
        </thead>
        <tbody>
          {Array.from(groups, ([caseId, analyses]) => (
            <Fragment key={caseId}>
              <tr>
                <th colSpan={7}>
                  <button
                    aria-expanded={!collapsed.has(caseId)}
                    onClick={() =>
                      setCollapsed((old) => {
                        const next = new Set(old);
                        if (next.has(caseId)) next.delete(caseId);
                        else next.add(caseId);
                        return next;
                      })
                    }
                  >
                    {caseName(caseId)} · {analyses.length} analyses
                  </button>
                </th>
              </tr>
              {!collapsed.has(caseId) &&
                analyses.map((a) => {
                  const j = a.jobs.at(-1);
                  return (
                    <tr key={a.id}>
                      <td>
                        <button
                          className="link"
                          onClick={() => void openDetail("Analysis", a.id)}
                        >
                          {caseName(a.case_id)}
                        </button>
                        <small>{a.id.slice(0, 10)}</small>
                      </td>
                      <td>
                        {a.engine === "llm" ? "LLM" : "Agentic"}
                        <small>
                          {a.endpoint_name} · {a.model}
                        </small>
                      </td>
                      <td>
                        <Badge value={a.status} />
                      </td>
                      <td>{date(a.created_at)}</td>
                      <td>
                        {date(j?.started_at)}
                        <small>{duration(j?.started_at, j?.finished_at)}</small>
                      </td>
                      <td className="actions">
                        <a className="review-link" href={`#/analyses/${a.id}`}>
                          Open analysis
                        </a>
                        {a.active_job ? (
                          <button
                            disabled={busy || !!j?.cancel_requested_at}
                            onClick={() => cancel(a.id)}
                          >
                            {j?.cancel_requested_at
                              ? "Cancel requested"
                              : "Cancel Analysis"}
                          </button>
                        ) : (
                          <>
                            {a.can_retry && (
                              <button
                                disabled={busy}
                                onClick={() => retry(a.id)}
                              >
                                Retry
                              </button>
                            )}
                            <button disabled={busy} onClick={() => runAgain(a)}>
                              Run Again
                            </button>
                          </>
                        )}
                      </td>
                      <td>
                        {a.status === "completed" && (
                          <AnnotationCompletion
                            analysis={a.id}
                            annotator={annotator}
                          />
                        )}
                      </td>
                    </tr>
                  );
                })}
            </Fragment>
          ))}
        </tbody>
      </table>
      {!rows.length && (
        <p className="empty">
          No analyses to show. Select cases to start an analysis.
        </p>
      )}
    </div>
  );
}
