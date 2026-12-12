export default function OverviewTab({ report }) {
  const routes = report.affected_routes || [];
  const jobs = report.affected_background_jobs || [];
  const actions = report.recommended_actions || [];
  const warnings = report.warnings || [];
  const limitations = report.limitations || [];
  const paths = report.dependency_paths || [];
  const langSummary = report.language_summary || null;
  const detectedLanguages = langSummary?.detected_languages || [];
  const changedFileDetails = report.changed_file_details || [];

  return (
    <div className="tab-stack">
      {detectedLanguages.length > 0 && (
        <section className="panel" aria-label="Detected languages and capabilities">
          <div className="row-between">
            <h3>Detected Languages &amp; Analysis Capabilities</h3>
            <span className="muted mono-sm">
              {langSummary.total_files} file(s) scanned &middot;{" "}
              {(langSummary.supported_languages || []).length} AST-supported &middot;{" "}
              {(langSummary.unsupported_languages || []).length} file-diff only
            </span>
          </div>
          <div className="repo-meta-strip">
            {detectedLanguages.map((entry) => {
              const isAst = entry.analysis_mode === "ast_and_graph";
              const caps = (entry.capabilities || [])
                .map((c) => c.replace(/_/g, " "))
                .join(", ");
              return (
                <span
                  key={entry.language}
                  className={`meta-chip ${isAst ? "meta-accent" : ""}`}
                  title={caps ? `Capabilities: ${caps}` : "File-level diff"}
                >
                  <strong>{entry.language}</strong>
                  <span>({entry.file_count})</span>
                  <span className={`badge ${isAst ? "badge-ok" : "badge-warn"}`}>
                    {isAst ? "AST + Graph" : "File Diff"}
                  </span>
                </span>
              );
            })}
          </div>
        </section>
      )}

      <div className="two-col-grid">
        <section className="panel">
          <h3>Recommended Review Actions</h3>
          {actions.length === 0 ? (
            <p className="muted">No specific review actions generated.</p>
          ) : (
            <ul className="compact-list">
              {actions.map((action) => (
                <li key={action} className="list-item action-item">
                  {action}
                </li>
              ))}
            </ul>
          )}
        </section>

        <section className="panel">
          <h3>Affected Files &amp; Imports</h3>
          <div className="sub-block">
            <h4>Changed Files ({report.changed_files.length})</h4>
            {report.changed_files.length === 0 ? (
              <p className="muted">No file changes detected.</p>
            ) : changedFileDetails.length > 0 ? (
              <ul className="compact-list">
                {changedFileDetails.map((detail) => (
                  <li key={detail.file_path} className="list-item row-between">
                    <div>
                      <code>{detail.file_path}</code>{" "}
                      <span className="badge badge-modified">{detail.language}</span>{" "}
                      <span
                        className={`badge ${
                          detail.analysis_mode === "ast_and_graph" ? "badge-ok" : "badge-warn"
                        }`}
                      >
                        {detail.analysis_mode === "ast_and_graph" ? "AST" : "Diff"}
                      </span>
                    </div>
                    <span className="muted mono-sm">
                      {detail.status} (+{detail.lines_added}/-{detail.lines_deleted})
                    </span>
                  </li>
                ))}
              </ul>
            ) : (
              <ul className="compact-list">
                {report.changed_files.map((f) => (
                  <li key={f} className="list-item">
                    <code>{f}</code>
                  </li>
                ))}
              </ul>
            )}
          </div>
          <div className="sub-block">
            <h4>Affected &amp; Importing Files ({report.affected_files.length})</h4>
            {report.affected_files.length === 0 ? (
              <p className="muted">No affected or importing files.</p>
            ) : (
              <ul className="compact-list">
                {report.affected_files.map((f) => (
                  <li key={f} className="list-item">
                    <code>{f}</code>
                  </li>
                ))}
              </ul>
            )}
          </div>
        </section>
      </div>

      <div className="two-col-grid">
        <section className="panel">
          <h3>Affected Web Routes ({routes.length})</h3>
          {routes.length === 0 ? (
            <p className="muted">No affected FastAPI/Flask routes detected.</p>
          ) : (
            <ul className="compact-list">
              {routes.map((route) => (
                <li key={`${route.node_id}-${route.path}`} className="list-item row-between">
                  <div>
                    <span className="badge badge-info">{route.method}</span>{" "}
                    <code>{route.path}</code>
                  </div>
                  <span className="muted mono-sm">
                    {route.node_id}:{route.line}
                  </span>
                </li>
              ))}
            </ul>
          )}
        </section>

        <section className="panel">
          <h3>Affected Background Jobs ({jobs.length})</h3>
          {jobs.length === 0 ? (
            <p className="muted">No affected background jobs detected.</p>
          ) : (
            <ul className="compact-list">
              {jobs.map((job) => (
                <li key={job.node_id} className="list-item">
                  <div className="row-between">
                    <code>{job.node_id}</code>
                    <span className="badge badge-accent">
                      {(job.registration_mechanisms && job.registration_mechanisms.length > 0
                        ? job.registration_mechanisms
                        : [job.kind]
                      ).join(", ")}
                    </span>
                  </div>
                  {job.execution_contexts && job.execution_contexts.length > 0 && (
                    <div className="muted mono-sm mt-xs">
                      Dispatched via{" "}
                      {job.execution_contexts
                        .map((ctx) => `${ctx.mechanism} in ${ctx.caller} (line ${ctx.line})`)
                        .join("; ")}
                    </div>
                  )}
                </li>
              ))}
            </ul>
          )}
        </section>
      </div>

      <section className="panel">
        <h3>Dependency Evidence ({paths.length})</h3>
        {paths.length === 0 ? (
          <p className="muted">No downstream dependency paths triggered.</p>
        ) : (
          <div className="evidence-list">
            {paths.map((entry, idx) => (
              <details key={`${entry.target}-${idx}`} className="evidence-item">
                <summary className="evidence-summary">
                  <code>{entry.target}</code>
                  <span
                    className={`badge ${
                      entry.relationship_kind === "heuristic_import"
                        ? "badge-warn"
                        : entry.relationship_kind.startsWith("historical")
                        ? "badge-deleted"
                        : "badge-ok"
                    }`}
                  >
                    {entry.relationship_kind}
                  </span>
                </summary>
                <div className="evidence-body">
                  <p>{entry.reason}</p>
                  {entry.path && entry.path.length > 0 && (
                    <div className="mono-sm muted">
                      Path: {entry.path.join(" -> ")}
                    </div>
                  )}
                </div>
              </details>
            ))}
          </div>
        )}
      </section>

      <div className="two-col-grid">
        <section className="panel">
          <h3>Warnings ({warnings.length})</h3>
          {warnings.length === 0 ? (
            <p className="muted">No warnings for this run.</p>
          ) : (
            <ul className="compact-list">
              {warnings.map((w) => (
                <li key={w} className="list-item border-warn">
                  {w}
                </li>
              ))}
            </ul>
          )}
        </section>

        <section className="panel">
          <h3>Static Analysis Scope &amp; Limitations</h3>
          <ul className="compact-list">
            {limitations.map((lim) => (
              <li key={lim} className="list-item muted">
                {lim}
              </li>
            ))}
          </ul>
        </section>
      </div>
    </div>
  );
}
