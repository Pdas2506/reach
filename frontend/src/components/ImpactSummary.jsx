function ItemList({ items, emptyText, badgeClass = "" }) {
  if (!items || items.length === 0) {
    return <p className="muted">{emptyText}</p>;
  }

  return (
    <ul className="item-list">
      {items.map((item) => (
        <li key={item} className={`item-row ${badgeClass}`}>
          <code>{item}</code>
        </li>
      ))}
    </ul>
  );
}

export default function ImpactSummary({ report }) {
  const changedCount =
    report.changed_functions.added.length +
    report.changed_functions.modified.length +
    report.changed_functions.deleted.length;
  const changedClasses = report.changed_classes || {
    added: [],
    modified: [],
    deleted: [],
  };
  const affectedJobs = report.affected_background_jobs || [];
  const hasClassChanges =
    changedClasses.added.length +
      changedClasses.modified.length +
      changedClasses.deleted.length >
    0;

  return (
    <div className="impact-section">
      <div className="stats-grid">
        <div className="stat-card">
          <span className="stat-label">Changed Functions</span>
          <strong className="stat-value">{changedCount}</strong>
        </div>
        <div className="stat-card">
          <span className="stat-label">Affected Functions</span>
          <strong className="stat-value">
            {report.affected_functions.all.length}
          </strong>
        </div>
        <div className="stat-card">
          <span className="stat-label">Affected Routes</span>
          <strong className="stat-value">{report.affected_routes.length}</strong>
        </div>
        <div className="stat-card">
          <span className="stat-label">Background Jobs</span>
          <strong className="stat-value">{affectedJobs.length}</strong>
        </div>
        <div className="stat-card">
          <span className="stat-label">Static Test Connections</span>
          <strong className="stat-value">{report.related_tests.length}</strong>
        </div>
        <div className="stat-card stat-card-warn">
          <span className="stat-label">No Static Test Connection</span>
          <strong className="stat-value">
            {report.functions_without_static_test_connection.length}
          </strong>
        </div>
      </div>

      <div className="cards-grid">
        <section className="panel">
          <h3>Changed Functions</h3>
          <div className="sub-group">
            <h4>Added ({report.changed_functions.added.length})</h4>
            <ItemList
              items={report.changed_functions.added}
              emptyText="No added functions."
              badgeClass="tag-added"
            />
          </div>
          <div className="sub-group">
            <h4>Modified ({report.changed_functions.modified.length})</h4>
            <ItemList
              items={report.changed_functions.modified}
              emptyText="No modified functions."
              badgeClass="tag-modified"
            />
          </div>
          <div className="sub-group">
            <h4>Deleted ({report.changed_functions.deleted.length})</h4>
            <ItemList
              items={report.changed_functions.deleted}
              emptyText="No deleted functions."
              badgeClass="tag-deleted"
            />
          </div>
        </section>

        <section className="panel">
          <h3>Potentially Affected Functions</h3>
          <div className="sub-group">
            <h4>Direct Callers ({report.affected_functions.direct.length})</h4>
            <ItemList
              items={report.affected_functions.direct}
              emptyText="No direct callers affected."
            />
          </div>
          <div className="sub-group">
            <h4>Indirect Callers ({report.affected_functions.indirect.length})</h4>
            <ItemList
              items={report.affected_functions.indirect}
              emptyText="No indirect callers affected."
            />
          </div>
        </section>

        <section className="panel">
          <h3>Files &amp; Imports</h3>
          <div className="sub-group">
            <h4>Changed Files ({report.changed_files.length})</h4>
            <ItemList
              items={report.changed_files}
              emptyText="No file changes detected."
            />
          </div>
          <div className="sub-group">
            <h4>Affected &amp; Importing Files ({report.affected_files.length})</h4>
            <ItemList
              items={report.affected_files}
              emptyText="No affected or importing files."
            />
          </div>
        </section>

        <section className="panel">
          <h3>Affected Web Routes</h3>
          {report.affected_routes.length === 0 ? (
            <p className="muted">No affected FastAPI/Flask routes detected.</p>
          ) : (
            <ul className="item-list">
              {report.affected_routes.map((route) => (
                <li key={`${route.node_id}-${route.path}`} className="item-row">
                  <span className="method-badge">{route.method}</span>{" "}
                  <code>{route.path}</code>
                  <span className="muted"> ({route.node_id})</span>
                </li>
              ))}
            </ul>
          )}
        </section>

        <section className="panel">
          <h3>Affected Background Jobs</h3>
          {affectedJobs.length === 0 ? (
            <p className="muted">No affected background jobs or scheduled tasks detected.</p>
          ) : (
            <ul className="item-list">
              {affectedJobs.map((job) => (
                <li key={`${job.node_id}-${job.line}`} className="item-row">
                  <span className="method-badge">{job.kind}</span>{" "}
                  <code>{job.node_id}</code>
                  <span className="muted"> (line {job.line})</span>
                </li>
              ))}
            </ul>
          )}
        </section>

        {hasClassChanges && (
          <section className="panel">
            <h3>Changed Classes</h3>
            <div className="sub-group">
              <h4>Added ({changedClasses.added.length})</h4>
              <ItemList
                items={changedClasses.added}
                emptyText="No added classes."
                badgeClass="tag-added"
              />
            </div>
            <div className="sub-group">
              <h4>Modified ({changedClasses.modified.length})</h4>
              <ItemList
                items={changedClasses.modified}
                emptyText="No modified classes."
                badgeClass="tag-modified"
              />
            </div>
            <div className="sub-group">
              <h4>Deleted ({changedClasses.deleted.length})</h4>
              <ItemList
                items={changedClasses.deleted}
                emptyText="No deleted classes."
                badgeClass="tag-deleted"
              />
            </div>
          </section>
        )}

        <section className="panel">
          <h3>Static Test Connections</h3>
          <p className="muted small-note">
            Tests statically reachable from changed code (not proven runtime coverage).
          </p>
          <ItemList
            items={report.related_tests}
            emptyText="No connected test_* functions detected."
          />
        </section>

        <section className="panel panel-warn">
          <h3>Changed Functions Without Static Test Connection</h3>
          <p className="muted small-note">
            Added or modified functions with no traced call from any test function.
          </p>
          <ItemList
            items={report.functions_without_static_test_connection}
            emptyText="All changed functions have a static test connection."
            badgeClass="tag-warn"
          />
        </section>
      </div>
    </div>
  );
}
