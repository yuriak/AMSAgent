import { useState } from "react";
import type { Snapshot } from "./api";
import { caseLabel } from "./api";
import { Badge, date } from "./components";

export function CasesPage({
  data,
  selected,
  setSelected,
  openDetail,
}: {
  data: Snapshot;
  selected: string[];
  setSelected: (ids: string[]) => void;
  openDetail: (kind: "Case" | "Analysis", id: string) => Promise<void>;
}) {
  const [query, setQuery] = useState("");
  const [source, setSource] = useState("");
  const filteredCases = data.cases.filter(
    (c) =>
      (!source || c.source === source) &&
      `${c.source} ${c.id} ${Object.entries(c.locator).flat().join(" ")}`
        .toLowerCase()
        .includes(query.toLowerCase()),
  );
  return (
    <>
      <div className="toolbar">
        <label>
          Find cases
          <input
            type="search"
            placeholder="Search source or locator"
            value={query}
            onChange={(e) => setQuery(e.target.value)}
          />
        </label>
        <label>
          Source
          <select value={source} onChange={(e) => setSource(e.target.value)}>
            <option value="">All sources</option>
            {[...new Set(data.cases.map((c) => c.source))].map((s) => (
              <option key={s} value={s}>
                {s.toUpperCase()}
              </option>
            ))}
          </select>
        </label>
        <span>{selected.length} selected</span>
        <button onClick={() => setSelected([])}>Clear selection</button>
      </div>
      <div className="table-wrap">
        <table>
          <thead>
            <tr>
              <th>
                <input
                  type="checkbox"
                  aria-label="Select all visible cases"
                  checked={
                    !!filteredCases.length &&
                    filteredCases.every((c) => selected.includes(c.id))
                  }
                  onChange={(e) =>
                    setSelected(
                      e.target.checked
                        ? [
                            ...new Set([
                              ...selected,
                              ...filteredCases.map((c) => c.id),
                            ]),
                          ]
                        : selected.filter(
                            (id) => !filteredCases.some((c) => c.id === id),
                          ),
                    )
                  }
                />
              </th>
              <th>Case</th>
              <th>Source</th>
              <th>Locator</th>
              <th>Review Time</th>
              <th>Analyses</th>
              <th>Latest Status</th>
              <th>Imported</th>
            </tr>
          </thead>
          <tbody>
            {filteredCases.map((c) => {
              const history = data.analyses
                .filter((a) => a.case_id === c.id)
                .sort((a, b) => b.created_at.localeCompare(a.created_at));
              return (
                <tr key={c.id}>
                  <td>
                    <input
                      aria-label={`Select ${caseLabel(c)}`}
                      type="checkbox"
                      checked={selected.includes(c.id)}
                      onChange={(e) =>
                        setSelected(
                          e.target.checked
                            ? [...selected, c.id]
                            : selected.filter((id) => id !== c.id),
                        )
                      }
                    />
                  </td>
                  <td>
                    <button
                      className="link"
                      onClick={() => void openDetail("Case", c.id)}
                    >
                      {caseLabel(c)}
                    </button>
                  </td>
                  <td>{c.source.toUpperCase()}</td>
                  <td>
                    {Object.entries(c.locator).map(([k, v]) => (
                      <small key={k}>
                        {k}: {String(v)}
                      </small>
                    ))}
                  </td>
                  <td>{date(c.review_time)}</td>
                  <td>{history.length}</td>
                  <td>
                    {history.length ? <Badge value={history[0].status} /> : "—"}
                  </td>
                  <td>{date(c.created_at)}</td>
                </tr>
              );
            })}
          </tbody>
        </table>
        {!filteredCases.length && (
          <p className="empty">
            {data.cases.length
              ? "No cases match your filters."
              : "Upload one or more Case Package ZIP files to get started."}
          </p>
        )}
      </div>
    </>
  );
}
