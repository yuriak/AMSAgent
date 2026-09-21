import { reviewNavigation } from "./review/Annotation";
import { AnalysisDetail } from "./review/AnalysisDetail";
import { CasesPage } from "./CasesPage";
import { AnalysisTable } from "./AnalysisTable";
import { useCallback, useEffect, useRef, useState } from "react";
import { request, operation, message, caseLabel, fileBase64 } from "./api";
import type { Analysis, Batch, Case, Endpoint, Snapshot } from "./api";
import {
  Badge,
  date,
  duration,
  EndpointDialog,
  Modal,
  Results,
  RunDialog,
} from "./components";

const pages = ["Overview", "Cases", "Analyses", "Settings"] as const;
type Page = (typeof pages)[number];
const currentPage = (): Page =>
  pages.find((p) => p.toLowerCase() === location.hash.slice(1).toLowerCase()) ||
  "Overview";
export default function App() {
  const [route, setRoute] = useState(location.hash);
  useEffect(() => {
    const update = async () => {
      const next = location.hash;
      if (!reviewNavigation.flush || (await reviewNavigation.flush()))
        setRoute(next);
      else history.replaceState(null, "", route || "#analyses");
    };
    window.addEventListener("hashchange", update);
    return () => window.removeEventListener("hashchange", update);
  }, [route]);
  const match = /^#\/analyses\/([A-Za-z0-9_-]+)$/.exec(route);
  return match ? (
    <AnalysisDetail key={match[1]} id={match[1]} />
  ) : (
    <ManagementApp />
  );
}
function ManagementApp() {
  const [page, setPage] = useState<Page>(currentPage);
  const [data, setData] = useState<Snapshot>();
  const [error, setError] = useState("");
  const [notice, setNotice] = useState("");
  const [busy, setBusy] = useState(false);
  const [query, setQuery] = useState("");
  const [status, setStatus] = useState("");
  const [engineFilter, setEngineFilter] = useState("");
  const [endpointFilter, setEndpointFilter] = useState("");
  const [selected, setSelected] = useState<string[]>([]);
  const [run, setRun] = useState<{
    cases: Case[];
    initial?: { engine: string; endpoint_id: string };
  }>();
  const [edit, setEdit] = useState<Endpoint | null | undefined>();
  const [detail, setDetail] = useState<{
    kind: "Case" | "Analysis";
    id: string;
    value?: Record<string, unknown>;
  }>();
  const [batch, setBatch] = useState<{ value: Batch; names?: string[] }>();
  const [checks, setChecks] = useState<Record<string, string>>({});
  const [capacity, setCapacity] = useState<number>();
  const uploads = useRef<HTMLInputElement>(null);
  const reportError = useCallback((e: unknown) => setError(message(e)), []);
  const refresh = useCallback(async () => {
    const snapshot = await request<Snapshot>("/management");
    setData(snapshot);
  }, []);
  useEffect(() => {
    let stopped = false;
    let timer: ReturnType<typeof setTimeout>;
    const poll = async () => {
      try {
        const snapshot = await request<Snapshot>("/management");
        if (!stopped) setData(snapshot);
      } catch (e) {
        if (!stopped) reportError(e);
      } finally {
        if (!stopped) timer = setTimeout(poll, document.hidden ? 10000 : 1500);
      }
    };
    void poll();
    return () => {
      stopped = true;
      clearTimeout(timer);
    };
  }, [reportError]);
  useEffect(() => {
    const change = () => {
      setPage(currentPage());
      setQuery("");
      setDetail(undefined);
    };
    window.addEventListener("hashchange", change);
    return () => window.removeEventListener("hashchange", change);
  }, []);
  const act = async (fn: () => Promise<void>) => {
    setError("");
    setBusy(true);
    try {
      await fn();
      await refresh();
    } catch (e) {
      reportError(e);
    } finally {
      setBusy(false);
    }
  };
  const caseName = (id: string) => {
    const c = data?.cases.find((c) => c.id === id);
    return c ? caseLabel(c) : id;
  };
  const openDetail = async (kind: "Case" | "Analysis", id: string) => {
    setDetail({ kind, id });
    try {
      const value = await request<Record<string, unknown>>(
        `/${kind === "Case" ? "cases" : "analyses"}/${id}/management`,
      );
      setDetail((d) => (d?.id === id ? { kind, id, value } : d));
    } catch (e) {
      setDetail(undefined);
      reportError(e);
    }
  };
  async function upload(files: File[]) {
    if (!files.length) return;
    await act(async () => {
      if (files.reduce((n, f) => n + f.size, 0) > 90 * 1024 * 1024)
        throw new Error("operation_failed");
      const packages = await Promise.all(
        files.map(async (f) => ({ base64: await fileBase64(f) })),
      );
      const value = await operation<Batch>("import", { packages });
      setBatch({ value, names: files.map((f) => f.name) });
    });
    if (uploads.current) uploads.current.value = "";
  }
  const analyses = (data?.analyses || [])
    .filter(
      (a) =>
        (!status || a.status === status) &&
        (!engineFilter || a.engine === engineFilter) &&
        (!endpointFilter || a.endpoint_id === endpointFilter) &&
        `${caseName(a.case_id)} ${a.id}`
          .toLowerCase()
          .includes(query.toLowerCase()),
    )
    .sort((a, b) => b.created_at.localeCompare(a.created_at));
  const runAgain = (a: Analysis) => {
    const c = data?.cases.find((c) => c.id === a.case_id);
    if (c)
      setRun({
        cases: [c],
        initial: { engine: a.engine, endpoint_id: a.endpoint_id },
      });
  };
  const check = (e: Endpoint) =>
    act(async () => {
      setChecks((v) => ({ ...v, [e.id]: "Checking…" }));
      try {
        await operation("endpoint_check", { id: e.id });
        setChecks((v) => ({
          ...v,
          [e.id]: `Available · ${new Date().toLocaleTimeString()}`,
        }));
      } catch (err) {
        setChecks((v) => ({ ...v, [e.id]: "Unavailable" }));
        throw err;
      }
    });
  function analysisTable(rows: Analysis[]) {
    return (
      <AnalysisTable
        rows={rows}
        caseName={caseName}
        openDetail={openDetail}
        busy={busy}
        cancel={(id) =>
          void act(async () => {
            await operation("cancel_analysis", { id });
            setNotice("Cancellation requested.");
          })
        }
        retry={(id) =>
          void act(async () => {
            await operation("retry_analysis", { id });
          })
        }
        runAgain={runAgain}
      />
    );
  }
  function endpointList() {
    return (
      <div className="endpoint-grid">
        {data?.endpoints.map((e) => (
          <article className="endpoint" key={e.id}>
            <header>
              <h3>{e.name}</h3>
              <Badge value={e.enabled ? "enabled" : "disabled"} />
            </header>
            <p>{e.profile.model}</p>
            <small>{e.base_url}</small>
            <p>
              Capacity: {e.max_active_runs} active{" "}
              {e.max_active_runs === 1 ? "run" : "runs"}
            </p>
            <div className="actions">
              <button disabled={busy} onClick={() => void check(e)}>
                Check connection
              </button>
              {page === "Settings" && (
                <>
                  <button onClick={() => setEdit(e)}>Edit</button>
                  <button
                    disabled={busy}
                    onClick={() =>
                      void act(async () => {
                        await operation("endpoint_patch", {
                          id: e.id,
                          changes: { enabled: !e.enabled },
                        });
                      })
                    }
                  >
                    {e.enabled ? "Disable" : "Enable"}
                  </button>
                </>
              )}
            </div>
            <small role="status">
              {checks[e.id] || "Not checked in this session"}
            </small>
          </article>
        ))}
        {!data?.endpoints.length && (
          <p className="empty">
            No model endpoints configured. Add one in Settings.
          </p>
        )}
      </div>
    );
  }
  const selectedCases =
    data?.cases.filter((c) => selected.includes(c.id)) || [];
  const detailAnalysis =
    detail?.kind === "Analysis"
      ? data?.analyses.find((a) => a.id === detail.id)
      : undefined;
  return (
    <div className="shell">
      <aside>
        <a href="#overview" className="brand">
          <span className="mark">A</span>
          <span>
            AMSAgent<small>APPLICATION MANAGEMENT</small>
          </span>
        </a>
        <nav aria-label="Main navigation">
          {pages.map((p) => (
            <a
              key={p}
              href={`#${p.toLowerCase()}`}
              aria-current={page === p ? "page" : undefined}
            >
              {p}
            </a>
          ))}
        </nav>
        <p className="sidebar-note">
          Blood culture review
          <br />
          Antimicrobial stewardship
        </p>
      </aside>
      <main>
        <header className="page-head">
          <div>
            <p className="eyebrow">WORKSPACE</p>
            <h1>{page}</h1>
            <p className="subtitle">
              {
                {
                  Overview: "Manage cases and follow analysis activity.",
                  Cases: "Import case packages and select cases for analysis.",
                  Analyses: "Monitor execution and manage analysis requests.",
                  Settings:
                    "Configure model connections and application capacity.",
                }[page]
              }
            </p>
          </div>
          {(page === "Overview" || page === "Cases") && (
            <div className="actions">
              <button disabled={busy} onClick={() => uploads.current?.click()}>
                Upload Cases
              </button>
              <button
                className="primary"
                disabled={busy}
                onClick={() => {
                  if (page === "Overview") location.hash = "cases";
                  else if (selectedCases.length)
                    setRun({ cases: selectedCases });
                  else setNotice("Select one or more cases first.");
                }}
              >
                Run Analysis
                {selectedCases.length ? ` (${selectedCases.length})` : ""}
              </button>
            </div>
          )}
        </header>
        <input
          ref={uploads}
          aria-label="Case packages"
          type="file"
          accept=".zip"
          multiple
          hidden
          onChange={(e) => void upload(Array.from(e.target.files || []))}
        />
        {error && (
          <div role="alert" className="alert error">
            {error}
            <button aria-label="Dismiss error" onClick={() => setError("")}>
              ×
            </button>
          </div>
        )}
        {notice && (
          <div role="status" className="alert">
            {notice}
            <button
              aria-label="Dismiss notification"
              onClick={() => setNotice("")}
            >
              ×
            </button>
          </div>
        )}
        {busy && <p role="status">Working…</p>}
        {!data ? (
          <p className="empty">Loading application…</p>
        ) : (
          <>
            {page === "Overview" && (
              <>
                <section className="counts">
                  {["running", "queued", "failed", "completed"].map((s) => (
                    <article key={s}>
                      <span>{s}</span>
                      <strong>
                        {data.analyses.filter((a) => a.status === s).length}
                      </strong>
                    </article>
                  ))}
                </section>
                <section>
                  <h2>Recent analysis activity</h2>
                  {analysisTable(
                    [...data.analyses]
                      .sort((a, b) => b.created_at.localeCompare(a.created_at))
                      .slice(0, 6),
                  )}
                </section>
                <section>
                  <h2>Model endpoints</h2>
                  {endpointList()}
                </section>
              </>
            )}
            {page === "Cases" && (
              <CasesPage
                data={data}
                selected={selected}
                setSelected={setSelected}
                openDetail={openDetail}
              />
            )}
            {page === "Analyses" && (
              <>
                <div className="toolbar">
                  <label>
                    Find analyses
                    <input
                      type="search"
                      value={query}
                      onChange={(e) => setQuery(e.target.value)}
                    />
                  </label>
                  <label>
                    Status
                    <select
                      value={status}
                      onChange={(e) => setStatus(e.target.value)}
                    >
                      <option value="">All statuses</option>
                      {[
                        "pending",
                        "queued",
                        "running",
                        "completed",
                        "failed",
                        "cancelled",
                        "lost",
                      ].map((s) => (
                        <option value={s} key={s}>
                          {s}
                        </option>
                      ))}
                    </select>
                  </label>
                  <label>
                    Engine
                    <select
                      value={engineFilter}
                      onChange={(e) => setEngineFilter(e.target.value)}
                    >
                      <option value="">All engines</option>
                      <option value="llm">LLM</option>
                      <option value="agentic">Agentic</option>
                    </select>
                  </label>
                  <label>
                    Endpoint
                    <select
                      value={endpointFilter}
                      onChange={(e) => setEndpointFilter(e.target.value)}
                    >
                      <option value="">All endpoints</option>
                      {data.endpoints.map((e) => (
                        <option key={e.id} value={e.id}>
                          {e.name}
                        </option>
                      ))}
                    </select>
                  </label>
                </div>
                {analysisTable(analyses)}
              </>
            )}
            {page === "Settings" && (
              <>
                <section className="section-head">
                  <h2>Model endpoints</h2>
                  <button className="primary" onClick={() => setEdit(null)}>
                    Add endpoint
                  </button>
                </section>
                {endpointList()}
                <section className="capacity">
                  <h2>Application capacity</h2>
                  <p>Maximum number of analyses running at the same time.</p>
                  <form
                    onSubmit={(e) => {
                      e.preventDefault();
                      void act(async () => {
                        await operation("settings_update", {
                          max_active_runs:
                            capacity ?? data.settings.max_active_runs,
                        });
                        setCapacity(undefined);
                        setNotice("Application capacity updated.");
                      });
                    }}
                  >
                    <label>
                      Max active analyses
                      <input
                        required
                        type="number"
                        min="1"
                        step="1"
                        value={capacity ?? data.settings.max_active_runs}
                        onChange={(e) => setCapacity(Number(e.target.value))}
                      />
                    </label>
                    <button disabled={busy}>Save capacity</button>
                  </form>
                </section>
              </>
            )}
          </>
        )}
        {run && data && (
          <RunDialog
            cases={run.cases}
            endpoints={data.endpoints}
            initial={run.initial}
            onClose={() => setRun(undefined)}
            onError={reportError}
            onDone={(value) => {
              setRun(undefined);
              setBatch({ value });
              void refresh().catch(reportError);
            }}
          />
        )}
        {edit !== undefined && (
          <EndpointDialog
            endpoint={edit || undefined}
            onClose={() => setEdit(undefined)}
            onError={reportError}
            onDone={() => {
              setEdit(undefined);
              void refresh().catch(reportError);
            }}
          />
        )}
        {batch && (
          <Modal
            title={batch.names ? "Import results" : "Submission results"}
            onClose={() => setBatch(undefined)}
          >
            <Results batch={batch.value} names={batch.names} />
            <footer>
              <button onClick={() => setBatch(undefined)}>Done</button>
            </footer>
          </Modal>
        )}
        {detail && (
          <Modal
            title={`${detail.kind} management`}
            onClose={() => setDetail(undefined)}
          >
            {!detail.value ? (
              <p>Loading metadata…</p>
            ) : detail.kind === "Case" ? (
              <>
                <dl>
                  {Object.entries(detail.value)
                    .filter(
                      ([k]) =>
                        !["package_path", "prepared_path", "analyses"].includes(
                          k,
                        ),
                    )
                    .map(([k, v]) => (
                      <div key={k}>
                        <dt>{k.replaceAll("_", " ")}</dt>
                        <dd>
                          {typeof v === "object"
                            ? JSON.stringify(v)
                            : String(v)}
                        </dd>
                      </div>
                    ))}
                </dl>
                <h3>Analysis history</h3>
                {(
                  data?.analyses.filter((a) => a.case_id === detail.id) || []
                ).map((a) => (
                  <p key={a.id}>
                    <button
                      className="link"
                      onClick={() => void openDetail("Analysis", a.id)}
                    >
                      {a.id}
                    </button>{" "}
                    <Badge value={a.status} />
                  </p>
                ))}
              </>
            ) : (
              <>
                <dl>
                  {Object.entries(detailAnalysis || detail.value)
                    .filter(
                      ([k]) => !["jobs", "can_retry", "active_job"].includes(k),
                    )
                    .map(([k, v]) => (
                      <div key={k}>
                        <dt>{k.replaceAll("_", " ")}</dt>
                        <dd>
                          {v === null
                            ? "—"
                            : typeof v === "object"
                              ? JSON.stringify(v)
                              : String(v)}
                        </dd>
                      </div>
                    ))}
                </dl>
                <h3>Job history</h3>
                <div className="table-wrap">
                  <table>
                    <thead>
                      <tr>
                        <th>Job</th>
                        <th>State</th>
                        <th>Started</th>
                        <th>Finished</th>
                        <th>Duration</th>
                        <th>Failure</th>
                      </tr>
                    </thead>
                    <tbody>
                      {(detailAnalysis?.jobs || []).map((j) => (
                        <tr key={j.id}>
                          <td>{j.id.slice(0, 10)}</td>
                          <td>
                            <Badge value={j.state} />
                          </td>
                          <td>{date(j.started_at)}</td>
                          <td>{date(j.finished_at)}</td>
                          <td>{duration(j.started_at, j.finished_at)}</td>
                          <td>{j.failure_code || "—"}</td>
                        </tr>
                      ))}
                    </tbody>
                  </table>
                </div>
              </>
            )}
          </Modal>
        )}
      </main>
    </div>
  );
}
