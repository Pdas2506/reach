import { useMemo, useState } from "react";

const STATUS_FILTERS = [
  { key: "all", label: "All" },
  { key: "added", label: "Added" },
  { key: "modified", label: "Modified" },
  { key: "deleted", label: "Deleted" },
  { key: "affected", label: "Affected App" },
  { key: "classes", label: "Classes" },
];

export default function ChangedSymbolsTab({ report }) {
  const [query, setQuery] = useState("");
  const [filter, setFilter] = useState("all");

  const evidenceByTarget = useMemo(() => {
    const map = {};
    for (const entry of report.dependency_paths || []) {
      if (!map[entry.target]) {
        map[entry.target] = [];
      }
      map[entry.target].push(entry);
    }
    return map;
  }, [report.dependency_paths]);

  const allSymbols = useMemo(() => {
    const items = [];
    const changedFns = report.changed_functions || { added: [], modified: [], deleted: [] };
    const changedCls = report.changed_classes || { added: [], modified: [], deleted: [] };
    const appAffected = report.affected_application_functions || report.affected_functions || { direct: [], indirect: [] };

    for (const id of changedFns.added) items.push({ id, status: "added", kind: "function", hop: "changed" });
    for (const id of changedFns.modified) items.push({ id, status: "modified", kind: "function", hop: "changed" });
    for (const id of changedFns.deleted) items.push({ id, status: "deleted", kind: "function", hop: "deleted" });

    for (const id of changedCls.added) items.push({ id, status: "added", kind: "class", hop: "changed" });
    for (const id of changedCls.modified) items.push({ id, status: "modified", kind: "class", hop: "changed" });
    for (const id of changedCls.deleted) items.push({ id, status: "deleted", kind: "class", hop: "deleted" });

    for (const id of appAffected.direct) items.push({ id, status: "affected", kind: "function", hop: "direct caller" });
    for (const id of appAffected.indirect) items.push({ id, status: "affected", kind: "function", hop: "indirect caller" });

    return items;
  }, [report]);

  const filteredSymbols = useMemo(() => {
    const lower = query.trim().toLowerCase();
    return allSymbols.filter((item) => {
      if (filter === "classes" && item.kind !== "class") return false;
      if (["added", "modified", "deleted", "affected"].includes(filter) && item.status !== filter) {
        return false;
      }
      if (lower && !item.id.toLowerCase().includes(lower)) return false;
      return true;
    });
  }, [allSymbols, filter, query]);

  return (
    <section className="panel">
      <div className="panel-header-row">
        <div>
          <h3>Changed &amp; Affected Symbols ({filteredSymbols.length})</h3>
          <p className="muted small-note">
            Filter changed functions, classes, and affected application callers.
          </p>
        </div>

        <div className="toolbar-controls">
          <input
            type="search"
            className="search-input"
            aria-label="Filter symbols"
            placeholder="Search symbol or file..."
            value={query}
            onChange={(e) => setQuery(e.target.value)}
          />
        </div>
      </div>

      <div className="filter-pills" role="group" aria-label="Symbol category filter">
        {STATUS_FILTERS.map((f) => (
          <button
            key={f.key}
            type="button"
            className={`chip-btn ${filter === f.key ? "chip-active" : ""}`}
            onClick={() => setFilter(f.key)}
          >
            {f.label}
          </button>
        ))}
      </div>

      {filteredSymbols.length === 0 ? (
        <p className="muted mt-md">No symbols match the current filter.</p>
      ) : (
        <div className="evidence-list mt-md">
          {filteredSymbols.map((item) => {
            const evidences = evidenceByTarget[item.id] || [];
            return (
              <details key={`${item.status}-${item.kind}-${item.id}`} className={`evidence-item border-${item.status}`}>
                <summary className="evidence-summary">
                  <div className="row-gap">
                    <code>{item.id}</code>
                    <span className="badge badge-neutral">{item.kind}</span>
                  </div>
                  <div className="row-gap">
                    <span className="muted tiny-label">{item.hop}</span>
                    <span className={`badge badge-${item.status}`}>{item.status}</span>
                  </div>
                </summary>
                <div className="evidence-body">
                  {evidences.length > 0 ? (
                    evidences.map((ev, i) => (
                      <p key={i} className="muted small-note">
                        <strong>{ev.relationship_kind}:</strong> {ev.reason}
                      </p>
                    ))
                  ) : (
                    <p className="muted small-note">
                      {item.status === "deleted"
                        ? "Symbol was removed between base and target revisions."
                        : "Directly changed symbol in selected Git diff."}
                    </p>
                  )}
                </div>
              </details>
            );
          })}
        </div>
      )}
    </section>
  );
}
