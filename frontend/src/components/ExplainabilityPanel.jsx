import { useState } from "react";

const KIND_LABELS = {
  static_call: { text: "Static Call (Confirmed)", className: "badge-static" },
  direct_change: { text: "Direct Change (Confirmed)", className: "badge-static" },
  heuristic_import: { text: "Import Heuristic", className: "badge-heuristic" },
};

const CATEGORY_FILTERS = [
  { key: "all", label: "All" },
  { key: "affected_function", label: "Affected Functions" },
  { key: "affected_route", label: "Routes" },
  { key: "affected_background_job", label: "Background Jobs" },
  { key: "related_test", label: "Tests" },
  { key: "importing_file", label: "Importing Files" },
];

export default function ExplainabilityPanel({
  dependencyPaths,
  warnings,
  limitations,
}) {
  const [filter, setFilter] = useState("all");

  const filteredPaths =
    filter === "all"
      ? dependencyPaths
      : dependencyPaths.filter((item) => item.category === filter);

  return (
    <div className="explain-grid">
      <section className="panel">
        <div className="panel-header-row">
          <div>
            <h3>Why Elements Are Included (Dependency Paths)</h3>
            <p className="muted small-note">
              Distinguishes confirmed static AST call paths from module-level import heuristics.
            </p>
          </div>
          <div className="filter-row">
            {CATEGORY_FILTERS.map((tab) => (
              <button
                key={tab.key}
                type="button"
                className={`chip-button ${filter === tab.key ? "chip-active" : ""}`}
                onClick={() => setFilter(tab.key)}
              >
                {tab.label}
              </button>
            ))}
          </div>
        </div>

        {filteredPaths.length === 0 ? (
          <p className="muted">No dependency paths for this filter.</p>
        ) : (
          <ul className="item-list">
            {filteredPaths.map((entry, idx) => {
              const badge = KIND_LABELS[entry.relationship_kind] || {
                text: entry.relationship_kind,
                className: "badge-static",
              };
              return (
                <li key={`${entry.target}-${idx}`} className="item-row path-row">
                  <div className="path-header">
                    <code>{entry.target}</code>
                    <span className={`kind-badge ${badge.className}`}>
                      {badge.text}
                    </span>
                  </div>
                  <p className="muted small-note">{entry.reason}</p>
                </li>
              );
            })}
          </ul>
        )}
      </section>

      <section className="panel">
        <h3>Warnings &amp; Analysis Limitations</h3>

        <div className="sub-group">
          <h4>Run Warnings ({warnings.length})</h4>
          {warnings.length === 0 ? (
            <p className="muted">No warnings for this analysis run.</p>
          ) : (
            <ul className="item-list">
              {warnings.map((warning) => (
                <li key={warning} className="item-row tag-warn">
                  {warning}
                </li>
              ))}
            </ul>
          )}
        </div>

        <div className="sub-group">
          <h4>Static Analysis Scope &amp; Limitations ({limitations.length})</h4>
          <ul className="item-list">
            {limitations.map((limitation) => (
              <li key={limitation} className="item-row">
                {limitation}
              </li>
            ))}
          </ul>
        </div>
      </section>
    </div>
  );
}
