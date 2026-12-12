import { fireEvent, render, screen, waitFor } from "@testing-library/react";
import { beforeEach, describe, expect, it, vi } from "vitest";
import App from "./App.jsx";

const SAMPLE_REPORT = {
  repo_path: "c:\\repos\\reach-demo",
  repo_name: "reach-demo",
  base_ref: "HEAD~1",
  target_ref: "HEAD",
  changed_files: ["models.py", "pricing.py"],
  changed_file_details: [
    { file_path: "models.py", status: "modified", language: "Python", analysis_mode: "ast_and_graph", lines_added: 2, lines_deleted: 1 },
    { file_path: "pricing.py", status: "modified", language: "Python", analysis_mode: "ast_and_graph", lines_added: 5, lines_deleted: 2 },
  ],
  language_summary: {
    total_files: 6,
    file_counts_by_language: { Python: 6 },
    detected_languages: [
      {
        language: "Python",
        file_count: 6,
        analysis_mode: "ast_and_graph",
        capabilities: ["ast_symbols", "dependency_graph"],
      },
    ],
    supported_languages: ["Python"],
    unsupported_languages: [],
    language_capabilities: { Python: ["ast_symbols", "dependency_graph"] },
  },
  changed_functions: {
    added: ["pricing.py::apply_loyalty_discount"],
    modified: ["pricing.py::calculate_tax"],
    deleted: ["pricing.py::legacy_fee"],
  },
  changed_classes: {
    added: [],
    modified: ["models.py::Order"],
    deleted: [],
  },
  affected_functions: {
    direct: ["services.py::build_invoice", "tests/test_pricing.py::test_calculate_tax"],
    indirect: ["api.py::checkout_endpoint"],
    all: ["api.py::checkout_endpoint", "services.py::build_invoice", "tests/test_pricing.py::test_calculate_tax"],
  },
  affected_application_functions: {
    direct: ["services.py::build_invoice"],
    indirect: ["api.py::checkout_endpoint"],
    all: ["api.py::checkout_endpoint", "services.py::build_invoice"],
  },
  affected_test_functions: {
    direct: ["tests/test_pricing.py::test_calculate_tax"],
    indirect: [],
    all: ["tests/test_pricing.py::test_calculate_tax"],
  },
  summary_counts: {
    changed_files: 2,
    changed_functions: 3,
    changed_classes: 1,
    affected_application_functions: 2,
    affected_test_functions: 1,
    total_affected_symbols: 3,
    affected_routes: 1,
    unique_background_jobs: 1,
    functions_without_static_test_connection: 1,
  },
  affected_files: ["api.py", "audit.py", "jobs.py", "services.py", "tests/test_pricing.py"],
  importing_files: ["audit.py", "services.py"],
  affected_routes: [
    {
      file_path: "api.py",
      function: "checkout_endpoint",
      node_id: "api.py::checkout_endpoint",
      method: "POST",
      path: "/checkout",
      line: 5,
    },
  ],
  affected_background_jobs: [
    {
      file_path: "jobs.py",
      function: "send_receipt_email",
      node_id: "jobs.py::send_receipt_email",
      kind: "@shared_task",
      line: 4,
      registration_mechanisms: ["@shared_task"],
      execution_contexts: [
        {
          caller: "api.py::checkout_endpoint",
          mechanism: "add_task()",
          file_path: "api.py",
          line: 8,
        },
      ],
    },
  ],
  related_tests: ["tests/test_pricing.py::test_calculate_tax"],
  functions_without_static_test_connection: ["pricing.py::apply_loyalty_discount"],
  dependency_paths: [
    {
      target: "api.py::checkout_endpoint",
      category: "affected_function",
      relationship_kind: "static_call",
      path: ["api.py::checkout_endpoint", "services.py::build_invoice", "pricing.py::calculate_tax"],
      reason: "Static call path: api.py::checkout_endpoint -> services.py::build_invoice -> pricing.py::calculate_tax",
    },
    {
      target: "tests/test_pricing.py::test_calculate_tax",
      category: "related_test",
      relationship_kind: "static_call",
      path: ["tests/test_pricing.py::test_calculate_tax", "pricing.py::calculate_tax"],
      reason: "Static call path: tests/test_pricing.py::test_calculate_tax -> pricing.py::calculate_tax",
    },
    {
      target: "audit.py",
      category: "importing_file",
      relationship_kind: "heuristic_import",
      path: ["audit.py", "pricing.py"],
      reason: "File-level import heuristic: 'audit.py' imports pricing.py.",
    },
  ],
  graph: {
    nodes: [
      { id: "pricing.py::calculate_tax", file_path: "pricing.py", name: "calculate_tax", role: "changed", symbol_type: "function", status: "modified", historical: false },
      { id: "pricing.py::legacy_fee", file_path: "pricing.py", name: "legacy_fee", role: "deleted", symbol_type: "function", status: "deleted", historical: true },
      { id: "models.py::Order", file_path: "models.py", name: "Order", role: "changed", symbol_type: "class", status: "modified", historical: false },
      { id: "api.py::checkout_endpoint", file_path: "api.py", name: "checkout_endpoint", role: "affected", symbol_type: "function", status: "affected", historical: false },
      { id: "tests/test_pricing.py::test_calculate_tax", file_path: "tests/test_pricing.py", name: "test_calculate_tax", role: "related_test", symbol_type: "function", status: "related_test", historical: false },
      { id: "audit.py::get_module_name", file_path: "audit.py", name: "get_module_name", role: "normal", symbol_type: "function", status: "normal", historical: false },
    ],
    edges: [
      { source: "api.py::checkout_endpoint", target: "pricing.py::calculate_tax" },
      { source: "tests/test_pricing.py::test_calculate_tax", target: "pricing.py::calculate_tax" },
    ],
    edge_details: [
      {
        source: "api.py::checkout_endpoint",
        target: "pricing.py::calculate_tax",
        relationship_type: "static_call",
        evidence: "api.py line 6: calls calculate_tax(...)",
        historical: false,
      },
      {
        source: "tests/test_pricing.py::test_calculate_tax",
        target: "pricing.py::calculate_tax",
        relationship_type: "static_call",
        evidence: "tests/test_pricing.py line 4: calls calculate_tax(...)",
        historical: false,
      },
    ],
  },
  recommended_actions: [
    "Review and add test coverage for changed function(s) with no detected static test connection: pricing.py::apply_loyalty_discount.",
  ],
  warnings: ["1 changed function(s) have no detected static connection from any test function."],
  limitations: ["Related tests reflect static call reachability from test_* functions, not proven runtime test execution or code coverage."],
  report_markdown:
    "# REACH Code Impact Analysis Report\n\n- **Repository:** `reach-demo`\n## Summary\n- **Changed functions:** 3\n",
  review_comment:
    "### REACH Static Impact Review\n\n**Changes:** 1 added, 1 modified, 1 deleted function(s)\n",
};

function mockApiResponses({ analyzeOk = true, publicMode = false } = {}) {
  global.fetch = vi.fn((url) => {
    if (url.endsWith("/health")) {
      return Promise.resolve({
        ok: true,
        json: async () => ({ status: "ok", service: "REACH", version: "0.1.0" }),
      });
    }
    if (url.endsWith("/config")) {
      return Promise.resolve({
        ok: true,
        json: async () => ({
          mode: publicMode ? "public" : "local",
          local_analysis_enabled: !publicMode,
          demo_repo_available: false,
          max_repo_files: 500,
          max_file_bytes: 1048576,
          rate_limit_per_minute: publicMode ? 60 : 0,
          demo_target: publicMode
            ? {
                kind: "github_repo",
                repo: "https://github.com/pallets/itsdangerous",
                base_ref: "7f4dcf8~1",
                target_ref: "7f4dcf8",
              }
            : null,
        }),
      });
    }
    if (url.endsWith("/repositories")) {
      return Promise.resolve({
        ok: true,
        json: async () => ({ repositories: publicMode ? [] : ["c:\\repos\\reach-demo"] }),
      });
    }
    if (url.includes("/github/repo?")) {
      return Promise.resolve({
        ok: true,
        json: async () => ({
          repo: "pallets/itsdangerous",
          html_url: "https://github.com/pallets/itsdangerous",
          default_branch: "main",
          description: "Safely pass trusted data",
          primary_language: "Python",
          languages: { Python: 50000 },
          size_kb: 420,
          is_private: false,
          python_detected: true,
          branches: ["main", "2.2.x"],
          recent_commits: [{ sha: "7f4dcf8", message: "Lazy sha1 access" }],
          warnings: [],
        }),
      });
    }
    if (url.endsWith("/github/analyze-repo")) {
      if (!analyzeOk) {
        return Promise.resolve({
          ok: false,
          status: 400,
          json: async () => ({ detail: "Git command failed: bad revision" }),
        });
      }
      return Promise.resolve({
        ok: true,
        json: async () => ({
          ...SAMPLE_REPORT,
          repo_path: "github://pallets/itsdangerous",
          repo_name: "pallets/itsdangerous",
        }),
      });
    }
    if (url.includes("/branches")) {
      return Promise.resolve({
        ok: true,
        json: async () => ({
          repo_path: "c:\\repos\\reach-demo",
          branches: ["main", "feature/tax"],
          recent_commits: [{ sha: "abc1234", message: "Update tax" }],
        }),
      });
    }
    if (url.includes("/github/pulls")) {
      return Promise.resolve({
        ok: true,
        json: async () => ({
          repo: "octocat/billing-app",
          pull_requests: [
            {
              number: 7,
              title: "Update tax rate",
              state: "open",
              author: "octocat",
              base_ref: "main",
              head_ref: "feature/tax",
              html_url: "https://github.com/octocat/billing-app/pull/7",
            },
          ],
        }),
      });
    }
    if (url.endsWith("/github/analyze")) {
      return Promise.resolve({
        ok: true,
        json: async () => ({
          ...SAMPLE_REPORT,
          repo_path: "github://octocat/billing-app",
          repo_name: "octocat/billing-app",
          pull_request: {
            number: 7,
            title: "Update tax rate",
            state: "open",
            author: "octocat",
            base_ref: "main",
            head_ref: "feature/tax",
            html_url: "https://github.com/octocat/billing-app/pull/7",
          },
        }),
      });
    }
    if (url.endsWith("/analyze")) {
      if (!analyzeOk) {
        return Promise.resolve({
          ok: false,
          status: 400,
          json: async () => ({ detail: "Git command failed: bad revision" }),
        });
      }
      return Promise.resolve({
        ok: true,
        json: async () => SAMPLE_REPORT,
      });
    }
    return Promise.reject(new Error(`Unexpected URL: ${url}`));
  });
}

describe("REACH Dashboard App", () => {
  beforeEach(() => {
    vi.restoreAllMocks();
  });

  it("defaults to GitHub Repository Comparison with no demo button and navigates all result tabs", async () => {
    mockApiResponses({ analyzeOk: true, publicMode: true });

    render(<App />);
    expect(await screen.findByText("Backend: Online")).toBeInTheDocument();

    // No demo controls and no local filesystem paths in public mode
    expect(screen.queryByRole("button", { name: /demo/i })).not.toBeInTheDocument();
    expect(screen.queryByRole("button", { name: "Local Git" })).not.toBeInTheDocument();
    expect(screen.queryByLabelText("Repository Path")).not.toBeInTheDocument();

    const repoUrlInput = screen.getByLabelText("GitHub Repository URL");
    fireEvent.change(repoUrlInput, {
      target: { value: "https://github.com/pallets/itsdangerous" },
    });
    fireEvent.click(screen.getByRole("button", { name: "Load Branches" }));

    expect(await screen.findByText("pallets/itsdangerous")).toBeInTheDocument();
    expect(await screen.findByText("2 branch(es) loaded")).toBeInTheDocument();

    fireEvent.click(screen.getByRole("button", { name: "Analyze Repository" }));

    // Overview tab
    expect(await screen.findByText("/checkout")).toBeInTheDocument();
    expect(screen.getByText("jobs.py::send_receipt_email")).toBeInTheDocument();
    expect(screen.getByText(/Dispatched via add_task\(\) in api\.py::checkout_endpoint/)).toBeInTheDocument();

    // Changed Symbols tab + search filter
    fireEvent.click(screen.getByRole("tab", { name: "Changed Symbols" }));
    expect(screen.getByText("models.py::Order")).toBeInTheDocument();
    expect(screen.getByText("pricing.py::legacy_fee")).toBeInTheDocument();
    fireEvent.change(screen.getByLabelText("Filter symbols"), {
      target: { value: "Order" },
    });
    expect(screen.getByText("models.py::Order")).toBeInTheDocument();
    expect(screen.queryByText("pricing.py::legacy_fee")).not.toBeInTheDocument();

    // Impact Graph tab + zoom + node inspector + toggle
    fireEvent.click(screen.getByRole("tab", { name: "Impact Graph" }));
    expect(screen.getByRole("img", { name: "Code dependency graph" })).toBeInTheDocument();
    expect(screen.getByRole("button", { name: "Graph node models.py::Order" })).toBeInTheDocument();
    expect(screen.getByRole("button", { name: "Graph node pricing.py::legacy_fee" })).toBeInTheDocument();

    fireEvent.click(screen.getByRole("button", { name: "Zoom in" }));
    expect(screen.getByText("115%")).toBeInTheDocument();
    fireEvent.click(screen.getByRole("button", { name: "Fit to View" }));
    expect(screen.getByText("100%")).toBeInTheDocument();

    fireEvent.click(screen.getByRole("button", { name: "Graph node api.py::checkout_endpoint" }));
    expect(screen.getByText(/Selected Node:/)).toBeInTheDocument();
    expect(screen.getByText("api.py line 6: calls calculate_tax(...)")).toBeInTheDocument();

    fireEvent.click(screen.getByLabelText("Show unchanged functions"));
    expect(screen.queryByRole("button", { name: "Graph node audit.py::get_module_name" })).not.toBeInTheDocument();

    // Tests tab
    fireEvent.click(screen.getByRole("tab", { name: "Tests" }));
    expect(screen.getByText("tests/test_pricing.py::test_calculate_tax")).toBeInTheDocument();
    expect(screen.getByText("pricing.py::apply_loyalty_discount")).toBeInTheDocument();

    // Review Report tab (Rendered, Raw Markdown, PR Review Comment)
    fireEvent.click(screen.getByRole("tab", { name: "Review Report" }));
    expect(screen.getByLabelText("Rendered impact report")).toHaveTextContent("reach-demo");
    fireEvent.click(screen.getByRole("button", { name: "Raw Markdown" }));
    expect(screen.getByLabelText("Generated Markdown impact report")).toHaveTextContent("# REACH Code Impact Analysis Report");
    fireEvent.click(screen.getByRole("button", { name: "PR Review Comment" }));
    expect(screen.getByLabelText("Generated Markdown impact report")).toHaveTextContent("### REACH Static Impact Review");
  });

  it("shows a clear error banner when repository analysis fails", async () => {
    mockApiResponses({ analyzeOk: false, publicMode: true });

    render(<App />);
    expect(await screen.findByText("Backend: Online")).toBeInTheDocument();

    fireEvent.change(screen.getByLabelText("GitHub Repository URL"), {
      target: { value: "https://github.com/pallets/itsdangerous" },
    });
    fireEvent.click(screen.getByRole("button", { name: "Analyze Repository" }));

    expect(await screen.findByRole("alert")).toHaveTextContent(
      "Git command failed: bad revision"
    );
  });

  it("supports Pull Request Analysis via PR browser and direct PR URL", async () => {
    mockApiResponses({ analyzeOk: true, publicMode: true });

    render(<App />);
    expect(await screen.findByText("Backend: Online")).toBeInTheDocument();

    fireEvent.click(screen.getByRole("button", { name: "Pull Request Analysis" }));

    const repoInput = screen.getByLabelText("GitHub Repository (owner/repo)");
    fireEvent.change(repoInput, { target: { value: "octocat/billing-app" } });
    fireEvent.click(screen.getByRole("button", { name: "Load PRs" }));

    expect(await screen.findByDisplayValue("7")).toBeInTheDocument();

    fireEvent.click(screen.getByRole("button", { name: "Analyze Pull Request" }));

    expect(await screen.findByText(/PR #7: Update tax rate/)).toBeInTheDocument();
    expect(screen.getByText("/checkout")).toBeInTheDocument();

    // Also test pasting a full PR URL directly
    fireEvent.change(screen.getByLabelText("GitHub Pull Request URL"), {
      target: { value: "https://github.com/encode/httpx/pull/3442" },
    });
    fireEvent.click(screen.getByRole("button", { name: "Analyze Pull Request" }));
    expect(await screen.findByText(/PR #7: Update tax rate/)).toBeInTheDocument();
  });

  it("preserves optional Local Git analysis in local development mode", async () => {
    mockApiResponses({ analyzeOk: true, publicMode: false });

    render(<App />);
    expect(await screen.findByText("Backend: Online")).toBeInTheDocument();

    // Still defaults to Repository Comparison without forcing demo mode
    expect(screen.getByLabelText("GitHub Repository URL")).toBeInTheDocument();

    fireEvent.click(screen.getByRole("button", { name: "Local Git" }));
    await waitFor(() => {
      expect(screen.getByLabelText("Repository Path")).toHaveValue("c:\\repos\\reach-demo");
    });

    fireEvent.click(screen.getByRole("button", { name: "Analyze Impact" }));
    expect(await screen.findByText("/checkout")).toBeInTheDocument();
  });

  it("renders detected languages and universal file-level diff for non-AST repositories", async () => {
    const docsReport = {
      ...SAMPLE_REPORT,
      repo_path: "monojitgoswami69/monojitgoswami69",
      repo_name: "monojitgoswami69/monojitgoswami69",
      changed_files: ["README.md", "assets/trust.webp"],
      changed_file_details: [
        { file_path: "README.md", status: "modified", language: "Markdown", analysis_mode: "file_diff_only", lines_added: 3, lines_deleted: 1 },
        { file_path: "assets/trust.webp", status: "added", language: "WebP", analysis_mode: "file_diff_only", lines_added: 0, lines_deleted: 0 },
      ],
      language_summary: {
        total_files: 24,
        file_counts_by_language: { SVG: 20, WebP: 2, Markdown: 1, YAML: 1 },
        detected_languages: [
          { language: "SVG", file_count: 20, analysis_mode: "file_diff_only", capabilities: ["file_diff"] },
          { language: "WebP", file_count: 2, analysis_mode: "file_diff_only", capabilities: ["file_diff"] },
          { language: "Markdown", file_count: 1, analysis_mode: "file_diff_only", capabilities: ["file_diff"] },
          { language: "YAML", file_count: 1, analysis_mode: "file_diff_only", capabilities: ["file_diff"] },
        ],
        supported_languages: [],
        unsupported_languages: ["Markdown", "SVG", "WebP", "YAML"],
        language_capabilities: {},
      },
      changed_functions: { added: [], modified: [], deleted: [] },
      changed_classes: { added: [], modified: [], deleted: [] },
      affected_functions: { direct: [], indirect: [], all: [] },
      affected_application_functions: { direct: [], indirect: [], all: [] },
      affected_test_functions: { direct: [], indirect: [], all: [] },
      affected_files: [],
      affected_routes: [],
      affected_background_jobs: [],
      related_tests: [],
      functions_without_static_test_connection: [],
      dependency_paths: [],
      warnings: ["Repository contains Markdown, SVG, WebP, YAML; universal file-level diff report generated."],
    };

    mockApiResponses({ analyzeOk: true, publicMode: true });
    const origFetch = global.fetch;
    global.fetch = vi.fn((url, opts) => {
      if (url.endsWith("/github/analyze-repo")) {
        return Promise.resolve({ ok: true, json: async () => docsReport });
      }
      return origFetch(url, opts);
    });

    render(<App />);
    expect(await screen.findByText("Backend: Online")).toBeInTheDocument();

    fireEvent.change(screen.getByLabelText("GitHub Repository URL"), {
      target: { value: "https://github.com/monojitgoswami69/monojitgoswami69" },
    });
    fireEvent.click(screen.getByRole("button", { name: "Analyze Repository" }));

    expect(await screen.findByText("Detected Languages & Analysis Capabilities")).toBeInTheDocument();
    expect(screen.getByText("assets/trust.webp")).toBeInTheDocument();
    expect(screen.getByText(/24 file\(s\) scanned/)).toBeInTheDocument();
  });

  it("allows cancelling an in-flight analysis and shows elapsed progress cleanly", async () => {
    mockApiResponses({ analyzeOk: true, publicMode: true });
    const origFetch = global.fetch;
    global.fetch = vi.fn((url, opts) => {
      if (url.endsWith("/github/analyze-repo")) {
        return new Promise((_resolve, reject) => {
          opts?.signal?.addEventListener("abort", () => {
            const abortErr = new Error("Aborted");
            abortErr.name = "AbortError";
            reject(abortErr);
          });
        });
      }
      return origFetch(url, opts);
    });

    render(<App />);
    expect(await screen.findByText("Backend: Online")).toBeInTheDocument();

    fireEvent.change(screen.getByLabelText("GitHub Repository URL"), {
      target: { value: "https://github.com/Pdas2506/reach" },
    });
    fireEvent.click(screen.getByRole("button", { name: "Analyze Repository" }));

    expect(await screen.findByText(/Elapsed:/)).toBeInTheDocument();
    fireEvent.click(screen.getByRole("button", { name: "Cancel" }));

    await waitFor(() => {
      expect(screen.queryByText(/Elapsed:/)).not.toBeInTheDocument();
    });
    expect(screen.getByRole("button", { name: "Analyze Repository" })).toBeEnabled();
  });
});
