import { useEffect, useState } from "react";
import {
  analyzeGitHubPullRequest,
  analyzeImpact,
  fetchBranches,
  fetchConfig,
  fetchGitHubPulls,
  fetchHealth,
  fetchRepositories,
} from "./api/reachClient.js";
import AnalysisForm from "./components/AnalysisForm.jsx";
import ChangedSymbolsTab from "./components/ChangedSymbolsTab.jsx";
import DependencyGraph from "./components/DependencyGraph.jsx";
import OverviewTab from "./components/OverviewTab.jsx";
import ReportPreview from "./components/ReportPreview.jsx";
import TestsTab from "./components/TestsTab.jsx";

const RESULT_TABS = [
  { id: "overview", label: "Overview" },
  { id: "symbols", label: "Changed Symbols" },
  { id: "graph", label: "Impact Graph" },
  { id: "tests", label: "Tests" },
  { id: "report", label: "Review Report" },
];

export default function App() {
  const [mode, setMode] = useState("local");
  const [deploymentMode, setDeploymentMode] = useState("local");
  const [localAnalysisEnabled, setLocalAnalysisEnabled] = useState(true);
  const [backendStatus, setBackendStatus] = useState("checking");
  const [repositories, setRepositories] = useState([]);
  const [repoPath, setRepoPath] = useState("");
  const [branches, setBranches] = useState([]);
  const [recentCommits, setRecentCommits] = useState([]);
  const [baseRef, setBaseRef] = useState("HEAD~1");
  const [targetRef, setTargetRef] = useState("HEAD");

  const [githubRepo, setGithubRepo] = useState("");
  const [pullRequests, setPullRequests] = useState([]);
  const [prNumber, setPrNumber] = useState("");
  const [loadingPulls, setLoadingPulls] = useState(false);

  const [activeTab, setActiveTab] = useState("overview");
  const [loading, setLoading] = useState(false);
  const [error, setError] = useState("");
  const [report, setReport] = useState(null);

  useEffect(() => {
    let active = true;

    async function loadInitialData() {
      try {
        await fetchHealth();
        if (!active) return;
        setBackendStatus("online");

        let config = null;
        try {
          config = await fetchConfig();
        } catch {
          config = null;
        }
        if (!active) return;

        const serverMode = config?.mode || "local";
        const isLocalEnabled = config?.local_analysis_enabled !== false;
        setDeploymentMode(serverMode);
        setLocalAnalysisEnabled(isLocalEnabled);

        const repoData = await fetchRepositories();
        if (!active) return;
        const found = repoData.repositories || [];
        setRepositories(found);
        if (found.length > 0) {
          setRepoPath(found[0]);
        }
        if (!isLocalEnabled) {
          setMode("github");
        }
      } catch {
        if (active) {
          setBackendStatus("offline");
        }
      }
    }

    loadInitialData();
    return () => {
      active = false;
    };
  }, []);

  useEffect(() => {
    let active = true;
    if (mode !== "local" || !repoPath.trim()) {
      setBranches([]);
      setRecentCommits([]);
      return;
    }

    async function loadRepoRefs() {
      try {
        const data = await fetchBranches(repoPath.trim());
        if (!active) return;
        setBranches(data.branches || []);
        setRecentCommits(data.recent_commits || []);
      } catch {
        if (active) {
          setBranches([]);
          setRecentCommits([]);
        }
      }
    }

    loadRepoRefs();
    return () => {
      active = false;
    };
  }, [mode, repoPath]);

  const handleLoadPullRequests = async () => {
    setLoadingPulls(true);
    setError("");
    try {
      const data = await fetchGitHubPulls(githubRepo.trim(), "open");
      const pulls = data.pull_requests || [];
      setPullRequests(pulls);
      if (pulls.length > 0) {
        setPrNumber(String(pulls[0].number));
      }
    } catch (err) {
      setError(err.message || "Failed to load GitHub pull requests.");
    } finally {
      setLoadingPulls(false);
    }
  };

  const runLocalAnalysis = async (targetRepo, base, target) => {
    setLoading(true);
    setError("");
    try {
      const result = await analyzeImpact({
        repo_path: targetRepo,
        base_ref: base,
        target_ref: target || null,
      });
      setReport(result);
    } catch (err) {
      setError(err.message || "Failed to run impact analysis.");
    } finally {
      setLoading(false);
    }
  };

  const handleAnalyze = async () => {
    if (mode === "local") {
      await runLocalAnalysis(repoPath.trim(), baseRef.trim(), targetRef.trim());
      return;
    }

    setLoading(true);
    setError("");
    try {
      const result = await analyzeGitHubPullRequest({
        repo: githubRepo.trim(),
        pr_number: Number(prNumber),
      });
      setReport(result);
    } catch (err) {
      setError(err.message || "Failed to run impact analysis.");
    } finally {
      setLoading(false);
    }
  };

  const handleRunDemoAnalysis = async () => {
    const demoRepo =
      repositories.find((r) => r.toLowerCase().endsWith("reach-demo")) ||
      repositories[0] ||
      repoPath.trim();
    if (!demoRepo) {
      setError("No permitted demo repository is available to analyze.");
      return;
    }
    setMode("local");
    setRepoPath(demoRepo);
    setBaseRef("HEAD~1");
    setTargetRef("HEAD");
    await runLocalAnalysis(demoRepo, "HEAD~1", "HEAD");
  };

  const counts = report?.summary_counts || {
    changed_files: report?.changed_files?.length || 0,
    changed_functions:
      (report?.changed_functions?.added?.length || 0) +
      (report?.changed_functions?.modified?.length || 0) +
      (report?.changed_functions?.deleted?.length || 0),
    changed_classes:
      (report?.changed_classes?.added?.length || 0) +
      (report?.changed_classes?.modified?.length || 0) +
      (report?.changed_classes?.deleted?.length || 0),
    affected_application_functions:
      report?.affected_application_functions?.all?.length ??
      report?.affected_functions?.all?.length ??
      0,
    affected_test_functions: report?.related_tests?.length || 0,
    affected_routes: report?.affected_routes?.length || 0,
    unique_background_jobs: report?.affected_background_jobs?.length || 0,
    functions_without_static_test_connection:
      report?.functions_without_static_test_connection?.length || 0,
  };

  const handleTabKeyDown = (event, index) => {
    if (event.key === "ArrowRight") {
      event.preventDefault();
      setActiveTab(RESULT_TABS[(index + 1) % RESULT_TABS.length].id);
    } else if (event.key === "ArrowLeft") {
      event.preventDefault();
      setActiveTab(
        RESULT_TABS[(index - 1 + RESULT_TABS.length) % RESULT_TABS.length].id
      );
    }
  };

  return (
    <div className="app-shell">
      <header className="top-nav">
        <div className="brand-group">
          <div className="brand-mark" aria-hidden="true">R</div>
          <div>
            <div className="brand-row">
              <h1>REACH</h1>
              <span className="version-tag">Static Impact Analyzer</span>
            </div>
            <p className="subtitle">
              AST call graphs, Git revision diffs, and static test reachability
            </p>
          </div>
        </div>

        <div className="nav-actions">
          <button
            type="button"
            className="btn-secondary"
            onClick={handleRunDemoAnalysis}
            disabled={loading || (repositories.length === 0 && !repoPath.trim())}
          >
            Run Demo Analysis
          </button>
          <div className={`status-pill status-${backendStatus}`}>
            <span className="status-dot" />
            Backend:{" "}
            {backendStatus === "online"
              ? "Online"
              : backendStatus === "offline"
              ? "Offline"
              : "Checking..."}
          </div>
        </div>
      </header>

      <main className="main-content">
        <AnalysisForm
          mode={mode}
          deploymentMode={deploymentMode}
          localAnalysisEnabled={localAnalysisEnabled}
          onModeChange={(nextMode) => {
            setMode(nextMode);
            setError("");
          }}
          repositories={repositories}
          repoPath={repoPath}
          onRepoPathChange={setRepoPath}
          branches={branches}
          recentCommits={recentCommits}
          baseRef={baseRef}
          onBaseRefChange={setBaseRef}
          targetRef={targetRef}
          onTargetRefChange={setTargetRef}
          githubRepo={githubRepo}
          onGithubRepoChange={setGithubRepo}
          pullRequests={pullRequests}
          prNumber={prNumber}
          onPrNumberChange={setPrNumber}
          loadingPulls={loadingPulls}
          onLoadPulls={handleLoadPullRequests}
          loading={loading}
          onSubmit={handleAnalyze}
        />

        {error && (
          <div className="error-banner" role="alert">
            <strong>Analysis Error:</strong> {error}
          </div>
        )}

        {loading && (
          <div className="panel loading-panel" role="status">
            <span className="spinner" aria-hidden="true" />
            <span>
              Parsing Python AST, building dependency graph, and tracing impact across revisions...
            </span>
          </div>
        )}

        {!loading && !report && !error && (
          <section className="panel empty-panel">
            <h3>Ready to Analyze</h3>
            <p className="muted">
              Select a repository and revisions above—or click{" "}
              <strong>Run Demo Analysis</strong> to inspect real multi-file changes in{" "}
              <code>reach-demo</code>.
            </p>
          </section>
        )}

        {report && (
          <div className="results-workspace">
            {report.pull_request && (
              <div className="pr-banner">
                <strong>
                  PR #{report.pull_request.number}: {report.pull_request.title}
                </strong>
                <span className="muted">
                  {" "}
                  ({report.pull_request.base_ref} &larr; {report.pull_request.head_ref} by{" "}
                  {report.pull_request.author})
                </span>
              </div>
            )}

            <section className="metrics-strip" aria-label="Analysis summary metrics">
              <div className="metric-cell">
                <span className="metric-label">Changed Symbols</span>
                <strong className="metric-value">
                  {counts.changed_functions + counts.changed_classes}
                </strong>
                <span className="metric-sub">
                  {counts.changed_functions} fn &middot; {counts.changed_classes} class
                </span>
              </div>

              <div className="metric-cell">
                <span className="metric-label">Affected App Functions</span>
                <strong className="metric-value">
                  {counts.affected_application_functions}
                </strong>
                <span className="metric-sub">Excludes test_* functions</span>
              </div>

              <div className="metric-cell">
                <span className="metric-label">Routes &amp; Unique Jobs</span>
                <strong className="metric-value">
                  {counts.affected_routes + counts.unique_background_jobs}
                </strong>
                <span className="metric-sub">
                  {counts.affected_routes} routes &middot; {counts.unique_background_jobs} jobs
                </span>
              </div>

              <div className="metric-cell">
                <span className="metric-label">Static Test Reachability</span>
                <strong className="metric-value">{counts.affected_test_functions}</strong>
                <span className="metric-sub">Connected test_* symbols</span>
              </div>

              <div className="metric-cell metric-warn">
                <span className="metric-label">No Static Test Connection</span>
                <strong className="metric-value">
                  {counts.functions_without_static_test_connection}
                </strong>
                <span className="metric-sub">Added/modified fn gaps</span>
              </div>
            </section>

            <div className="tabs-bar" role="tablist" aria-label="Analysis views">
              {RESULT_TABS.map((tab, idx) => (
                <button
                  key={tab.id}
                  type="button"
                  role="tab"
                  aria-selected={activeTab === tab.id}
                  className={`tab-btn ${activeTab === tab.id ? "tab-active" : ""}`}
                  onClick={() => setActiveTab(tab.id)}
                  onKeyDown={(e) => handleTabKeyDown(e, idx)}
                >
                  {tab.label}
                </button>
              ))}
            </div>

            <div role="tabpanel">
              {activeTab === "overview" && <OverviewTab report={report} />}
              {activeTab === "symbols" && <ChangedSymbolsTab report={report} />}
              {activeTab === "graph" && <DependencyGraph graph={report.graph} />}
              {activeTab === "tests" && <TestsTab report={report} />}
              {activeTab === "report" && (
                <ReportPreview
                  markdown={report.report_markdown}
                  reviewComment={report.review_comment}
                />
              )}
            </div>
          </div>
        )}
      </main>
    </div>
  );
}
