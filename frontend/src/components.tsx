import { useEffect, useRef, useState } from "react";
import type { FormEvent, ReactNode } from "react";
import { caseLabel, operation, message } from "./api";
import type { Case, Endpoint, Batch } from "./api";

export function Badge({ value }: { value: string }) {
  return <span className={`badge ${value}`}>{value.replaceAll("_", " ")}</span>;
}
export const date = (value?: string | null) =>
  value ? new Date(value).toLocaleString() : "—";
export function duration(start?: string | null, end?: string | null) {
  if (!start) return "—";
  const secs = Math.max(
    0,
    Math.round(
      ((end ? Date.parse(end) : Date.now()) - Date.parse(start)) / 1000,
    ),
  );
  return `${Math.floor(secs / 60)}m ${secs % 60}s`;
}
export function Modal({
  title,
  children,
  onClose,
}: {
  title: string;
  children: ReactNode;
  onClose: () => void;
}) {
  const ref = useRef<HTMLDialogElement>(null);
  useEffect(() => {
    const el = ref.current;
    el?.showModal();
    return () => el?.close();
  }, []);
  return (
    <dialog ref={ref} aria-label={title} onCancel={onClose}>
      <header className="dialog-head">
        <h2>{title}</h2>
        <button aria-label="Close dialog" onClick={onClose}>
          ×
        </button>
      </header>
      {children}
    </dialog>
  );
}
export function Results({ batch, names }: { batch: Batch; names?: string[] }) {
  return (
    <section className="results" aria-label="Operation results">
      <h3>
        {batch.submitted !== undefined
          ? `${batch.submitted} submitted / ${batch.failed} failed`
          : `${batch.outcomes.filter((o) => o.status === "imported").length} imported / ${batch.outcomes.filter((o) => o.status === "reused").length} reused / ${batch.failed} failed`}
      </h3>
      <ul>
        {batch.outcomes.map((o, i) => (
          <li key={i}>
            <span>
              {names?.[o.index ?? i] || o.case_id || `Input ${i + 1}`}
            </span>{" "}
            <Badge value={o.status} />
            {o.failure_code && (
              <details>
                <summary>Diagnostics</summary>
                <code>{o.failure_code}</code>
              </details>
            )}
          </li>
        ))}
      </ul>
    </section>
  );
}
export function RunDialog({
  cases,
  endpoints,
  initial,
  onClose,
  onDone,
  onError,
}: {
  cases: Case[];
  endpoints: Endpoint[];
  initial?: { engine: string; endpoint_id: string };
  onClose: () => void;
  onDone: (b: Batch) => void;
  onError: (e: unknown) => void;
}) {
  const [engine, setEngine] = useState(initial?.engine || "llm");
  const [endpoint, setEndpoint] = useState(
    endpoints.find((e) => e.enabled && e.id === initial?.endpoint_id)?.id ||
      endpoints.find((e) => e.enabled)?.id ||
      "",
  );
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");
  async function submit(e: FormEvent) {
    e.preventDefault();
    setBusy(true);
    try {
      onDone(
        await operation<Batch>("bulk_analysis", {
          case_ids: cases.map((c) => c.id),
          engine,
          endpoint_id: endpoint,
        }),
      );
    } catch (error) {
      setError(message(error));
      onError(error);
    } finally {
      setBusy(false);
    }
  }
  return (
    <Modal
      title="Run Analysis"
      onClose={() => {
        if (!busy) onClose();
      }}
    >
      <form onSubmit={submit}>
        {error && <p role="alert">{error}</p>}
        <p>
          {cases.length} selected {cases.length === 1 ? "case" : "cases"}
        </p>
        <ul className="selected-cases">
          {cases.map((c) => (
            <li key={c.id}>{caseLabel(c)}</li>
          ))}
        </ul>
        <label>
          Reasoning Engine
          <select value={engine} onChange={(e) => setEngine(e.target.value)}>
            <option value="llm">LLM Reasoning</option>
            <option value="agentic">Agentic Reasoning</option>
          </select>
        </label>
        <label>
          Model Endpoint
          <select
            required
            value={endpoint}
            onChange={(e) => setEndpoint(e.target.value)}
          >
            <option value="" disabled>
              Select an endpoint
            </option>
            {endpoints
              .filter((e) => e.enabled)
              .map((e) => (
                <option value={e.id} key={e.id}>
                  {e.name} · {e.profile.model}
                </option>
              ))}
          </select>
        </label>
        {!endpoints.some((e) => e.enabled) && (
          <p>Add or enable a model endpoint in Settings first.</p>
        )}
        <footer>
          <button type="button" disabled={busy} onClick={onClose}>
            Cancel
          </button>
          <button className="primary" disabled={busy || !endpoint}>
            {busy ? "Submitting…" : "Submit analyses"}
          </button>
        </footer>
      </form>
    </Modal>
  );
}
export function EndpointDialog({
  endpoint,
  onClose,
  onDone,
  onError,
}: {
  endpoint?: Endpoint;
  onClose: () => void;
  onDone: () => void;
  onError: (e: unknown) => void;
}) {
  const [name, setName] = useState(endpoint?.name || "");
  const [url, setUrl] = useState(endpoint?.base_url || "");
  const [model, setModel] = useState(endpoint?.profile.model || "");
  const [key, setKey] = useState("");
  const [replaceKey, setReplaceKey] = useState(!endpoint);
  const [enabled, setEnabled] = useState(endpoint?.enabled ?? true);
  const [capacity, setCapacity] = useState(endpoint?.max_active_runs || 1);
  const [profile, setProfile] = useState(
    JSON.stringify(endpoint?.profile || {}, null, 2),
  );
  const [advanced, setAdvanced] = useState(false);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");
  async function submit(e: FormEvent) {
    e.preventDefault();
    setBusy(true);
    try {
      const config = {
        name,
        base_url: url,
        enabled,
        max_active_runs: capacity,
        profile: { ...(advanced ? JSON.parse(profile) : {}), model },
        ...(replaceKey ? { api_key: key } : {}),
      };
      await operation(
        endpoint ? "endpoint_patch" : "endpoint_put",
        endpoint ? { id: endpoint.id, changes: config } : { config },
      );
      setKey("");
      onDone();
    } catch (error) {
      setError(message(error));
      onError(error);
    } finally {
      setBusy(false);
    }
  }
  return (
    <Modal
      title={endpoint ? "Edit Model Endpoint" : "Add Model Endpoint"}
      onClose={onClose}
    >
      <form onSubmit={submit}>
        {error && <p role="alert">{error}</p>}
        <label>
          Name
          <input
            required
            value={name}
            onChange={(e) => setName(e.target.value)}
          />
        </label>
        <label>
          Base URL
          <input
            required
            type="url"
            placeholder="http://localhost:8000/v1"
            value={url}
            onChange={(e) => setUrl(e.target.value)}
          />
        </label>
        <label>
          Model
          <input
            required
            value={model}
            onChange={(e) => setModel(e.target.value)}
          />
        </label>
        {endpoint && (
          <label className="check">
            <input
              type="checkbox"
              checked={replaceKey}
              onChange={(e) => setReplaceKey(e.target.checked)}
            />
            Replace API Key (leave empty to clear)
          </label>
        )}
        <label>
          API Key
          <input
            type="password"
            autoComplete="new-password"
            disabled={!replaceKey}
            value={key}
            placeholder={
              endpoint?.has_api_key
                ? "Configured · preserved unless replaced"
                : "Optional"
            }
            onChange={(e) => setKey(e.target.value)}
          />
        </label>
        <label>
          Max Active Runs
          <input
            required
            min="1"
            step="1"
            type="number"
            value={capacity}
            onChange={(e) => setCapacity(Number(e.target.value))}
          />
        </label>
        <label className="check">
          <input
            type="checkbox"
            checked={enabled}
            onChange={(e) => setEnabled(e.target.checked)}
          />
          Enabled
        </label>
        <details onToggle={(e) => setAdvanced(e.currentTarget.open)}>
          <summary>Advanced ModelProfile JSON</summary>
          <p>
            Model uses the field above. Other provided fields update the
            existing profile.
          </p>
          <label>
            ModelProfile JSON
            <textarea
              rows={8}
              value={profile}
              onChange={(e) => setProfile(e.target.value)}
            />
          </label>
        </details>
        <footer>
          <button type="button" onClick={onClose}>
            Cancel
          </button>
          <button className="primary" disabled={busy}>
            {busy ? "Saving…" : "Save endpoint"}
          </button>
        </footer>
      </form>
    </Modal>
  );
}
