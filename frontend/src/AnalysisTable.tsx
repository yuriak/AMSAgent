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
  return (
    <div className="table-wrap">
      <table>
        <thead>
          <tr>
            <th>Case</th>
            <th>Engine / Endpoint</th>
            <th>Status</th>
            <th>Created</th>
            <th>Started / Duration</th>
            <th>Actions</th>
          </tr>
        </thead>
        <tbody>
          {rows.map((a) => {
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
                        <button disabled={busy} onClick={() => retry(a.id)}>
                          Retry
                        </button>
                      )}
                      <button disabled={busy} onClick={() => runAgain(a)}>
                        Run Again
                      </button>
                    </>
                  )}
                </td>
              </tr>
            );
          })}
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
