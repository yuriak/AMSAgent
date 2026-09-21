import { useEffect, useState } from "react";
import { operation } from "../api";
import { Modal } from "../components";
import { Markdown } from "./Markdown";
import type { SourceTarget, WorkspaceFile, SourcePage } from "./types";
export function SourceDrawer({
  id,
  files,
  target,
  onClose,
}: {
  id: string;
  files: WorkspaceFile[];
  target: SourceTarget;
  onClose: () => void;
}) {
  const [file, setFile] = useState(target.path || files[0]?.path || "");
  const [query, setQuery] = useState("");
  const [jump, setJump] = useState(target.start || "");
  const [bounds, setBounds] = useState<{ start?: string; end?: string }>({
    start: target.start,
    end: target.end,
  });
  const [page, setPage] = useState(0);
  const [value, setValue] = useState<SourcePage>();
  const [error, setError] = useState("");
  useEffect(() => {
    let ignore = false;
    setValue(undefined);
    setError("");
    if (file)
      operation<SourcePage>("workspace_page", {
        identifier: id,
        path: file,
        page,
        limit: 30,
        query,
        id_start: bounds.start,
        id_end: bounds.end,
      })
        .then((v) => {
          if (!ignore) setValue(v);
        })
        .catch(() => {
          if (!ignore) setError("Source file or reference is unavailable.");
        });
    return () => {
      ignore = true;
    };
  }, [id, file, page, query, bounds]);
  return (
    <Modal title="Source Data" onClose={onClose}>
      <div className="source-toolbar">
        <label>
          File
          <select
            aria-label="File"
            value={file}
            onChange={(e) => {
              setFile(e.target.value);
              setPage(0);
              setQuery("");
              setJump("");
              setBounds({});
            }}
          >
            {files.map((f) => (
              <option key={f.path} value={f.path}>
                {f.path}
                {f.is_dictionary ? " · Data Dictionary" : ""}
              </option>
            ))}
          </select>
        </label>
        <label>
          Cell search
          <input
            value={query}
            onChange={(e) => {
              setQuery(e.target.value);
              setPage(0);
              setBounds({});
            }}
          />
        </label>
        <form
          onSubmit={(e) => {
            e.preventDefault();
            const [start, end] = jump.split(/\s*[–-]\s*/);
            setBounds({ start: start || undefined, end });
            setPage(0);
          }}
        >
          <label>
            CSV ID or range
            <input value={jump} onChange={(e) => setJump(e.target.value)} />
          </label>
          <button>Jump to ID</button>
        </form>
        <a
          className="download"
          href={`/analyses/${encodeURIComponent(id)}/source-download?path=${encodeURIComponent(file)}`}
          download={file.split("/").at(-1)}
        >
          Download exact file
        </a>
      </div>
      {error && <p role="alert">{error}</p>}
      {!value && !error && <p>Loading source…</p>}
      {value?.resolved === false && (
        <p role="alert">
          Unresolved ID/range. No positional row was substituted.
        </p>
      )}
      {value?.kind === "text" &&
        (file.endsWith(".md") ? (
          <Markdown text={value.text || ""} />
        ) : (
          <pre>{value.text}</pre>
        ))}
      {value?.kind === "csv" && (
        <>
          <div className="table-wrap source-table">
            <table>
              <thead>
                <tr>
                  {value.columns?.map((c) => (
                    <th key={c}>{c}</th>
                  ))}
                </tr>
              </thead>
              <tbody>
                {value.rows?.map((r, i) => (
                  <tr
                    key={i}
                    className={
                      value.highlight_ids?.includes(r.id) ? "cited-row" : ""
                    }
                  >
                    {value.columns?.map((c) => (
                      <td key={c}>
                        {r[c] || <span className="empty-cell">—</span>}
                      </td>
                    ))}
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
          <footer>
            <span>
              {value.total} matching rows · Page {(value.page || 0) + 1}
            </span>
            <button
              disabled={!value.page}
              onClick={() => {
                setBounds({});
                setPage((value.page || 0) - 1);
              }}
            >
              Previous page
            </button>
            <button
              disabled={
                ((value.page || 0) + 1) * (value.limit || 30) >=
                (value.total || 0)
              }
              onClick={() => {
                setBounds({});
                setPage((value.page || 0) + 1);
              }}
            >
              Next page
            </button>
          </footer>
        </>
      )}
    </Modal>
  );
}
export function KnowledgeView({
  id,
  passage,
  onClose,
}: {
  id: string;
  passage: string;
  onClose: () => void;
}) {
  const [value, setValue] = useState<Record<string, unknown>>();
  const [error, setError] = useState(false);
  useEffect(() => {
    let ignore = false;
    operation<Record<string, unknown>>("knowledge_passage", {
      identifier: id,
      passage_id: passage,
    })
      .then((v) => {
        if (!ignore) setValue(v);
      })
      .catch(() => {
        if (!ignore) setError(true);
      });
    return () => {
      ignore = true;
    };
  }, [id, passage]);
  return (
    <Modal title="Clinical Knowledge" onClose={onClose}>
      <p className="knowledge-label">{passage}</p>
      {error ? (
        <p role="alert">
          This reference could not be resolved in this analysis's knowledge
          snapshot.
        </p>
      ) : value ? (
        <>
          <h3>{String(value.document_title)}</h3>
          <p>{(value.section_path as string[]).join(" › ")}</p>
          <Markdown text={String(value.text)} />
          <small>
            Document: {String(value.document_id)} · Version:{" "}
            {String(value.document_version || "Not specified")}
          </small>
          {typeof value.source_url === "string" &&
            /^https?:\/\//.test(value.source_url) && (
              <a href={value.source_url} target="_blank" rel="noreferrer">
                Original source
              </a>
            )}
        </>
      ) : (
        <p>Loading reference…</p>
      )}
    </Modal>
  );
}
