import { useMemo, useState } from "react";

export default function TestsTab({ report }) {
  const [query, setQuery] = useState("");
  const relatedTests = report.related_tests || [];
  const unconnected = report.functions_without_static_test_connection || [];

  const testEvidenceMap = useMemo(() => {
    const map = {};
    for (const entry of report.dependency_paths || []) {
      if (entry.category === "related_test") {
        map[entry.target] = entry;
      }
    }
    return map;
  }, [report.dependency_paths]);

  const lower = query.trim().toLowerCase();
  const filteredTests = relatedTests.filter((t) => !lower || t.toLowerCase().includes(lower));
  const filteredGaps = unconnected.filter((fn) => !lower || fn.toLowerCase().includes(lower));

  return (
    <div className="tab-stack">
      <div className="panel compact-bar">
        <div>
          <h3>Static Test Reachability</h3>
          <p className="muted small-note">
            Lists test_* functions with a static AST call path to changed symbols—not proven runtime execution or code coverage.
          </p>
        </div>
        <input
          type="search"
          className="search-input"
          aria-label="Filter tests and gaps"
          placeholder="Search tests or functions..."
          value={query}
          onChange={(e) => setQuery(e.target.value)}
        />
      </div>

      <div className="two-col-grid">
        <section className="panel">
          <h3>Statically Connected Tests ({filteredTests.length})</h3>
          {filteredTests.length === 0 ? (
            <p className="muted">No statically connected test_* functions detected.</p>
          ) : (
            <div className="evidence-list">
              {filteredTests.map((testId) => {
                const ev = testEvidenceMap[testId];
                return (
                  <details key={testId} className="evidence-item border-test">
                    <summary className="evidence-summary">
                      <code>{testId}</code>
                      <span className="badge badge-ok">static reachability</span>
                    </summary>
                    <div className="evidence-body">
                      <p className="muted small-note">
                        {ev ? ev.reason : "Direct or indirect static call path to changed symbol."}
                      </p>
                    </div>
                  </details>
                );
              })}
            </div>
          )}
        </section>

        <section className="panel border-warn-panel">
          <h3>No Detected Static Test Connection ({filteredGaps.length})</h3>
          <p className="muted small-note">
            Added or modified application functions with no traced call from any test_* function.
          </p>
          {filteredGaps.length === 0 ? (
            <p className="muted">All changed application functions have a detected static test connection.</p>
          ) : (
            <ul className="compact-list">
              {filteredGaps.map((fn) => (
                <li key={fn} className="list-item border-warn">
                  <code>{fn}</code>
                </li>
              ))}
            </ul>
          )}
        </section>
      </div>
    </div>
  );
}
