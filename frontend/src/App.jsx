import { useEffect, useRef, useState } from "react";
import {
  analyzeGitHubPullRequest,
  analyzeGitHubRepository,
  analyzeImpact,
  fetchBranches,
  fetchConfig,
  fetchGitHubPulls,
  fetchGitHubRepoInfo,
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
  const [mode, setMode] = useState("github-repo");
  const [deploymentMode, setDeploymentMode] = useState("local");
  const [localAnalysisEnabled, setLocalAnalysisEnabled] = useState(true);
  const [backendStatus, setBackendStatus] = useState("checking");
  const [repositories, setRepositories] = useState([]);
  const [repoPath, setRepoPath] = useState("");
  const [branches, setBranches] = useState([]);
  const [recentCommits, setRecentCommits] = useState([]);
  const [baseRef, setBaseRef] = useState("HEAD~1");
  const [targetRef, setTargetRef] = useState("HEAD");

  const [githubRepoUrl, setGithubRepoUrl] = useState("");
  const [githubRepoInfo, setGithubRepoInfo] = useState(null);
  const [loadingRepoInfo, setLoadingRepoInfo] = useState(false);
  const [repoInfoError, setRepoInfoError] = useState("");
  const [githubBaseRef, setGithubBaseRef] = useState("HEAD~1");
  const [githubTargetRef, setGithubTargetRef] = useState("HEAD");

  const [prUrl, setPrUrl] = useState("");
  const [githubRepo, setGithubRepo] = useState("");
  const [pullRequests, setPullRequests] = useState([]);
  const [prNumber, setPrNumber] = useState("");
  const [loadingPulls, setLoadingPulls] = useState(false);

  const [activeTab, setActiveTab] = useState("overview");
  const [loading, setLoading] = useState(false);
  const [loadingStage, setLoadingStage] = useState("");
  const [elapsedSeconds, setElapsedSeconds] = useState(0);
  const [error, setError] = useState("");
  const [report, setReport] = useState(null);
  const analysisAbortRef = useRef(null);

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

        if (isLocalEnabled) {
          const repoData = await fetchRepositories();
          if (!active) return;
          const found = repoData.repositories || [];
          setRepositories(found);
          if (found.length > 0) {
            setRepoPath(found[0]);
          }
        } else {
          setRepositories([]);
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

  const handleLoadGitHubRepoInfo = async (targetRepoInput, preserveRefs = false) => {
    const cleaned = (targetRepoInput ?? githubRepoUrl).trim();
    if (!cleaned) {
      setGithubRepoInfo(null);
      setRepoInfoError("");
      return;
    }
    setLoadingRepoInfo(true);
    setRepoInfoError("");
    try {
      const info = await fetchGitHubRepoInfo(cleaned);
      setGithubRepoInfo(info);
      if (!preserveRefs && info.default_branch) {
        setGithubTargetRef(info.default_branch);
        setGithubBaseRef(`${info.default_branch}~1`);
      }
    } catch (err) {
      setGithubRepoInfo(null);
      setRepoInfoError(err.message || "Failed to load repository metadata.");
    } finally {
      setLoadingRepoInfo(false);
    }
  };

  useEffect(() => {
    if (mode !== "github-repo") return;
    const trimmed = githubRepoUrl.trim();
    const looksLikeRepo =
      /^https:\/\/github\.com\/[A-Za-z0-9._-]+\/[A-Za-z0-9._-]+/.test(trimmed) ||
      /^[A-Za-z0-9._-]+\/[A-Za-z0-9._-]+$/.test(trimmed);
    if (!looksLikeRepo) {
      setGithubRepoInfo(null);
      setRepoInfoError("");
      return;
    }

    const timer = setTimeout(() => {
      handleLoadGitHubRepoInfo(trimmed, false);
    }, 450);

    return () => clearTimeout(timer);
  }, [mode, githubRepoUrl]);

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

  useEffect(() => {
    if (!loading) {
      setElapsedSeconds(0);
      return;
    }
    const start = Date.now();
    const interval = setInterval(() => {
      setElapsedSeconds(Math.floor((Date.now() - start) / 1000));
    }, 1000);
    return () => clearInterval(interval);
  }, [loading]);

  useEffect(() => {
    return () => {
      if (analysisAbortRef.current) {
        analysisAbortRef.current.abort();
      }
    };
  }, []);

  const startAnalysisController = () => {
    if (analysisAbortRef.current) {
      analysisAbortRef.current.abort();
    }
    const controller = new AbortController();
    analysisAbortRef.current = controller;
    return controller;
  };

  const handleCancelAnalysis = () => {
    if (analysisAbortRef.current) {
      analysisAbortRef.current.abort();
      analysisAbortRef.current = null;
    }
    setLoading(false);
    setLoadingStage("");
  };

  const runLocalAnalysis = async (targetRepo, base, target) => {
    const controller = startAnalysisController();
    setLoading(true);
    setLoadingStage(
      "Detecting repository languages, parsing ASTs, building dependency graph, and computing diff impact..."
    );
    setError("");
    try {
      const result = await analyzeImpact(
        {
          repo_path: targetRepo,
          base_ref: base,
          target_ref: target || null,
        },
        { signal: controller.signal }
      );
      setReport(result);
      setActiveTab("overview");
    } catch (err) {
      if (err?.name !== "CancelledError") {
        setError(err.message || "Failed to run impact analysis.");
      }
    } finally {
      if (analysisAbortRef.current === controller) {
        analysisAbortRef.current = null;
        setLoading(false);
        setLoadingStage("");
      }
    }
  };

  const runGitHubRepoAnalysis = async (targetRepo, base, target) => {
    const controller = startAnalysisController();
    setLoading(true);
    setLoadingStage(
      "Cloning public GitHub repository into an isolated temporary directory, parsing ASTs, and computing downstream impact..."
    );
    setError("");
    try {
      const result = await analyzeGitHubRepository(
        {
          repo: targetRepo,
          base_ref: base,
          target_ref: target,
        },
        { signal: controller.signal }
      );
      setReport(result);
      setActiveTab("overview");
    } catch (err) {
      if (err?.name !== "CancelledError") {
        setError(err.message || "Failed to analyze public GitHub repository.");
      }
    } finally {
      if (analysisAbortRef.current === controller) {
        analysisAbortRef.current = null;
        setLoading(false);
        setLoadingStage("");
      }
    }
  };

  const handleAnalyze = async () => {
    if (mode === "local") {
      await runLocalAnalysis(repoPath.trim(), baseRef.trim(), targetRef.trim());
      return;
    }

    if (mode === "github-repo") {
      await runGitHubRepoAnalysis(
        githubRepoUrl.trim(),
        githubBaseRef.trim(),
        githubTargetRef.trim()
      );
      return;
    }

    const controller = startAnalysisController();
    setLoading(true);
    setLoadingStage(
      "Fetching pull request revisions, isolating fork/branch diffs, and mapping static test reachability..."
    );
    setError("");
    try {
      const trimmedPrUrl = prUrl.trim();
      const payload = trimmedPrUrl
        ? { pr_url: trimmedPrUrl }
        : { repo: githubRepo.trim(), pr_number: Number(prNumber) };
      const result = await analyzeGitHubPullRequest(payload, { signal: controller.signal });
      setReport(result);
      setActiveTab("overview");
    } catch (err) {
      if (err?.name !== "CancelledError") {
        setError(err.message || "Failed to run impact analysis.");
      }
    } finally {
      if (analysisAbortRef.current === controller) {
        analysisAbortRef.current = null;
        setLoading(false);
        setLoadingStage("");
      }
    }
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
          githubRepoUrl={githubRepoUrl}
          onGithubRepoUrlChange={setGithubRepoUrl}
          githubRepoInfo={githubRepoInfo}
          loadingRepoInfo={loadingRepoInfo}
          repoInfoError={repoInfoError}
          onLoadRepoInfo={() => handleLoadGitHubRepoInfo(githubRepoUrl, false)}
          githubBaseRef={githubBaseRef}
          onGithubBaseRefChange={setGithubBaseRef}
          githubTargetRef={githubTargetRef}
          onGithubTargetRefChange={setGithubTargetRef}
          prUrl={prUrl}
          onPrUrlChange={setPrUrl}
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
            <div className="loading-text-group">
              <span>
                {elapsedSeconds >= 8 && mode !== "local"
                  ? "Parsing multi-language ASTs, building dependency graph, and tracing static test reachability..."
                  : elapsedSeconds >= 3 && mode !== "local"
                    ? "Extracting changed files and scanning repository symbols..."
                    : loadingStage ||
                      "Detecting repository languages, parsing ASTs, building dependency graph, and computing diff impact..."}
              </span>
              <span className="muted mono-sm">Elapsed: {elapsedSeconds}s</span>
            </div>
            <button
              type="button"
              className="btn-secondary btn-sm"
              onClick={handleCancelAnalysis}
            >
              Cancel
            </button>
          </div>
        )}

        {!loading && !report && !error && (
          <section className="panel empty-panel">
            <h3>Ready to Analyze</h3>
            <p className="muted">
              Paste any public GitHub repository URL or pull request URL above to compare
              branches, commit SHAs, or pull requests without installing anything locally. Supports
              Python, JavaScript/JSX, TypeScript/TSX, and Java dependency graphs, plus universal
              file-level diff analysis for any repository.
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
