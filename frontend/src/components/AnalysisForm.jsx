export default function AnalysisForm({
  mode,
  deploymentMode = "local",
  localAnalysisEnabled = true,
  onModeChange,
  repositories,
  repoPath,
  onRepoPathChange,
  branches,
  recentCommits,
  baseRef,
  onBaseRefChange,
  targetRef,
  onTargetRefChange,
  githubRepo,
  onGithubRepoChange,
  pullRequests,
  prNumber,
  onPrNumberChange,
  loadingPulls,
  onLoadPulls,
  loading,
  onSubmit,
}) {
  const handleFormSubmit = (event) => {
    event.preventDefault();
    onSubmit();
  };

  return (
    <form className="panel target-panel" onSubmit={handleFormSubmit}>
      <div className="panel-header-row">
        <div>
          <h2 className="panel-title">Target Revision Scope</h2>
          <p className="muted small-note">
            {mode === "local"
              ? localAnalysisEnabled
                ? "Compare two Git revisions inside a permitted local repository."
                : "Public demo mode disables arbitrary local paths; use the bundled demo or GitHub PR mode."
              : "Inspect changes and downstream impact for a GitHub Pull Request."}
          </p>
        </div>

        <div className="segmented-control" role="group" aria-label="Analysis source mode">
          <button
            type="button"
            className={`seg-btn ${mode === "local" ? "seg-active" : ""}`}
            onClick={() => onModeChange("local")}
          >
            Local Git
          </button>
          <button
            type="button"
            className={`seg-btn ${mode === "github" ? "seg-active" : ""}`}
            onClick={() => onModeChange("github")}
          >
            GitHub PR
          </button>
        </div>
      </div>

      {mode === "local" ? (
        <>
          <div className="form-grid">
            <div className="field">
              <label htmlFor="repo-select">Permitted Repositories</label>
              <select
                id="repo-select"
                value={repositories.includes(repoPath) ? repoPath : ""}
                onChange={(event) => {
                  if (event.target.value) {
                    onRepoPathChange(event.target.value);
                  }
                }}
              >
                <option value="">
                  {repositories.length > 0
                    ? "-- Select a repository --"
                    : "-- No repositories auto-discovered --"}
                </option>
                {repositories.map((repo) => (
                  <option key={repo} value={repo}>
                    {repo}
                  </option>
                ))}
              </select>
            </div>

            <div className="field">
              <label htmlFor="repo-path">Repository Path</label>
              <input
                id="repo-path"
                type="text"
                value={repoPath}
                onChange={(event) => onRepoPathChange(event.target.value)}
                placeholder={
                  deploymentMode === "public"
                    ? "demo://reach-demo (local paths disabled in public mode)"
                    : "e.g. ./reach-demo or /repos/python-service"
                }
                readOnly={!localAnalysisEnabled}
                required
              />
            </div>

            <div className="field">
              <label htmlFor="base-ref">Base Revision</label>
              <input
                id="base-ref"
                type="text"
                value={baseRef}
                onChange={(event) => onBaseRefChange(event.target.value)}
                placeholder="HEAD~1 or main"
                list="git-refs-list"
                required
              />
            </div>

            <div className="field">
              <label htmlFor="target-ref">Target Revision</label>
              <input
                id="target-ref"
                type="text"
                value={targetRef}
                onChange={(event) => onTargetRefChange(event.target.value)}
                placeholder="HEAD or feature-branch"
                list="git-refs-list"
              />
            </div>
          </div>

          <datalist id="git-refs-list">
            <option value="HEAD" />
            <option value="HEAD~1" />
            {branches.map((branch) => (
              <option key={branch} value={branch} />
            ))}
            {recentCommits.map((commit) => (
              <option key={commit.sha} value={commit.sha}>
                {`${commit.sha} - ${commit.message}`}
              </option>
            ))}
          </datalist>

          {recentCommits.length > 0 && (
            <div className="commit-hints">
              <span className="muted tiny-label">Recent commits:</span>
              {recentCommits.slice(0, 4).map((commit) => (
                <button
                  key={commit.sha}
                  type="button"
                  className="chip-btn"
                  onClick={() => onBaseRefChange(commit.sha)}
                  title={`Set base revision to ${commit.sha}`}
                >
                  <code>{commit.sha}</code> {commit.message}
                </button>
              ))}
            </div>
          )}
        </>
      ) : (
        <div className="form-grid">
          <div className="field field-wide">
            <label htmlFor="github-repo">GitHub Repository (owner/repo)</label>
            <div className="inline-row">
              <input
                id="github-repo"
                type="text"
                value={githubRepo}
                onChange={(event) => onGithubRepoChange(event.target.value)}
                placeholder="e.g. octocat/hello-world"
                required
              />
              <button
                type="button"
                className="btn-secondary"
                onClick={onLoadPulls}
                disabled={loadingPulls || !githubRepo.trim()}
              >
                {loadingPulls ? "Loading..." : "Load PRs"}
              </button>
            </div>
          </div>

          <div className="field">
            <label htmlFor="pr-select">Pull Request</label>
            <select
              id="pr-select"
              value={String(prNumber)}
              onChange={(event) => onPrNumberChange(event.target.value)}
            >
              <option value="">
                {pullRequests.length > 0
                  ? "-- Choose a Pull Request --"
                  : "-- Load PRs or enter number --"}
              </option>
              {pullRequests.map((pr) => (
                <option key={pr.number} value={String(pr.number)}>
                  {`#${pr.number}: ${pr.title} (${pr.base_ref} <- ${pr.head_ref})`}
                </option>
              ))}
            </select>
          </div>

          <div className="field">
            <label htmlFor="pr-number">PR Number</label>
            <input
              id="pr-number"
              type="number"
              min="1"
              value={prNumber}
              onChange={(event) => onPrNumberChange(event.target.value)}
              placeholder="e.g. 7"
              required
            />
          </div>
        </div>
      )}

      <div className="form-footer">
        <button className="btn-primary" type="submit" disabled={loading}>
          {loading
            ? "Running Static Analysis..."
            : mode === "local"
            ? "Analyze Impact"
            : "Analyze Pull Request"}
        </button>
      </div>
    </form>
  );
}
