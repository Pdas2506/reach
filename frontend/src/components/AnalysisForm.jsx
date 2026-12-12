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
  githubRepoUrl = "",
  onGithubRepoUrlChange = () => {},
  githubRepoInfo = null,
  loadingRepoInfo = false,
  repoInfoError = "",
  onLoadRepoInfo = () => {},
  githubBaseRef = "HEAD~1",
  onGithubBaseRefChange = () => {},
  githubTargetRef = "HEAD",
  onGithubTargetRefChange = () => {},
  prUrl = "",
  onPrUrlChange = () => {},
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

  const githubBranches = githubRepoInfo?.branches || [];
  const githubCommits = githubRepoInfo?.recent_commits || [];

  return (
    <form className="panel target-panel" onSubmit={handleFormSubmit}>
      <div className="panel-header-row">
        <div>
          <h2 className="panel-title">Target Revision Scope</h2>
          <p className="muted small-note">
            {mode === "local"
              ? "Compare two Git revisions inside a permitted local repository."
              : mode === "github-repo"
              ? "Validate any public GitHub repository and compare branches or commit SHAs in isolation."
              : "Paste a public GitHub Pull Request URL or select a PR (including fork PRs) to analyze."}
          </p>
        </div>

        <div className="segmented-control" role="group" aria-label="Analysis source mode">
          <button
            type="button"
            className={`seg-btn ${mode === "github-repo" ? "seg-active" : ""}`}
            onClick={() => onModeChange("github-repo")}
          >
            Repository Comparison
          </button>
          <button
            type="button"
            className={`seg-btn ${mode === "github" ? "seg-active" : ""}`}
            onClick={() => onModeChange("github")}
          >
            Pull Request Analysis
          </button>
          {localAnalysisEnabled && (
            <button
              type="button"
              className={`seg-btn ${mode === "local" ? "seg-active" : ""}`}
              onClick={() => onModeChange("local")}
            >
              Local Git
            </button>
          )}
        </div>
      </div>

      {mode === "local" && localAnalysisEnabled ? (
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
                placeholder="e.g. /repos/python-service"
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
      ) : mode === "github-repo" ? (
        <>
          <div className="form-grid">
            <div className="field field-wide">
              <label htmlFor="github-repo-url">GitHub Repository URL</label>
              <div className="inline-row">
                <input
                  id="github-repo-url"
                  type="text"
                  value={githubRepoUrl}
                  onChange={(event) => onGithubRepoUrlChange(event.target.value)}
                  placeholder="https://github.com/pallets/itsdangerous"
                  required
                />
                <button
                  type="button"
                  className="btn-secondary"
                  onClick={onLoadRepoInfo}
                  disabled={loadingRepoInfo || !githubRepoUrl.trim()}
                >
                  {loadingRepoInfo ? "Validating..." : "Load Branches"}
                </button>
              </div>
              <span className="field-hint">
                Accepts public <code>https://github.com/owner/repo</code> URLs or{" "}
                <code>owner/repo</code>. Supports Python, JavaScript/JSX, TypeScript/TSX, and Java
                AST analysis, plus universal file-level diffing for all other repositories.
              </span>
            </div>

            <div className="field">
              <label htmlFor="github-base-ref">Base Branch or Commit</label>
              <input
                id="github-base-ref"
                type="text"
                value={githubBaseRef}
                onChange={(event) => onGithubBaseRefChange(event.target.value)}
                placeholder="main~1 or commit SHA"
                list="github-refs-list"
                required
              />
            </div>

            <div className="field">
              <label htmlFor="github-target-ref">Target Branch or Commit</label>
              <input
                id="github-target-ref"
                type="text"
                value={githubTargetRef}
                onChange={(event) => onGithubTargetRefChange(event.target.value)}
                placeholder="main or commit SHA"
                list="github-refs-list"
                required
              />
            </div>
          </div>

          <datalist id="github-refs-list">
            <option value="HEAD" />
            <option value="HEAD~1" />
            {githubBranches.map((branch) => (
              <option key={branch} value={branch} />
            ))}
            {githubCommits.map((commit) => (
              <option key={commit.sha} value={commit.sha}>
                {`${commit.sha} - ${commit.message}`}
              </option>
            ))}
          </datalist>

          {repoInfoError && (
            <div className="inline-warning-banner" role="status">
              {repoInfoError}
            </div>
          )}

          {githubRepoInfo && (
            <div className="repo-meta-strip" aria-label="Repository metadata">
              <span className="meta-chip meta-accent">{githubRepoInfo.repo}</span>
              <span className="meta-chip">
                Default: <code>{githubRepoInfo.default_branch}</code>
              </span>
              {githubRepoInfo.primary_language && (
                <span className="meta-chip">
                  Primary: {githubRepoInfo.primary_language}
                </span>
              )}
              {githubRepoInfo.supported_languages && githubRepoInfo.supported_languages.length > 0 ? (
                <span className="meta-chip">
                  AST + Graph: {githubRepoInfo.supported_languages.join(", ")}
                </span>
              ) : (
                <span className="meta-chip">
                  Analysis: Universal File-Level Diff
                </span>
              )}
              <span className="meta-chip">
                {githubBranches.length} branch(es) loaded
              </span>
              {githubRepoInfo.size_kb > 0 && (
                <span className="meta-chip">
                  {(githubRepoInfo.size_kb / 1024).toFixed(1)} MB
                </span>
              )}
              {githubRepoInfo.warnings?.map((warn) => (
                <span key={warn} className="meta-chip meta-warn">
                  {warn}
                </span>
              ))}
            </div>
          )}

          {githubCommits.length > 0 && (
            <div className="commit-hints">
              <span className="muted tiny-label">Recent commits (click for base):</span>
              {githubCommits.slice(0, 4).map((commit) => (
                <button
                  key={commit.sha}
                  type="button"
                  className="chip-btn"
                  onClick={() => onGithubBaseRefChange(commit.sha)}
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
            <label htmlFor="pr-url">GitHub Pull Request URL</label>
            <input
              id="pr-url"
              type="text"
              value={prUrl}
              onChange={(event) => onPrUrlChange(event.target.value)}
              placeholder="https://github.com/encode/httpx/pull/3442 (or load from repository below)"
            />
          </div>

          <div className="field field-wide">
            <label htmlFor="github-repo">GitHub Repository (owner/repo)</label>
            <div className="inline-row">
              <input
                id="github-repo"
                type="text"
                value={githubRepo}
                onChange={(event) => onGithubRepoChange(event.target.value)}
                placeholder="e.g. encode/httpx or https://github.com/encode/httpx"
                required={!prUrl.trim()}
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
              placeholder="e.g. 3442"
              required={!prUrl.trim()}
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
            : mode === "github-repo"
            ? "Analyze Repository"
            : "Analyze Pull Request"}
        </button>
      </div>
    </form>
  );
}
