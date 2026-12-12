const configuredBase = import.meta.env.VITE_API_BASE_URL;
const API_BASE_URL =
  configuredBase !== undefined && configuredBase !== ""
    ? configuredBase.replace(/\/+$/, "")
    : import.meta.env.DEV
      ? "http://127.0.0.1:8000"
      : "";

async function parseJsonResponse(response) {
  const data = await response.json().catch(() => ({}));
  if (!response.ok) {
    const message =
      typeof data.detail === "string"
        ? data.detail
        : `Request failed with status ${response.status}`;
    throw new Error(message);
  }
  return data;
}

export async function fetchHealth() {
  const response = await fetch(`${API_BASE_URL}/health`);
  return parseJsonResponse(response);
}

export async function fetchConfig() {
  const response = await fetch(`${API_BASE_URL}/config`);
  return parseJsonResponse(response);
}

export async function fetchRepositories() {
  const response = await fetch(`${API_BASE_URL}/repositories`);
  return parseJsonResponse(response);
}

export async function fetchBranches(repoPath) {
  const params = new URLSearchParams({ repo_path: repoPath });
  const response = await fetch(`${API_BASE_URL}/branches?${params.toString()}`);
  return parseJsonResponse(response);
}

export async function analyzeImpact(payload) {
  const response = await fetch(`${API_BASE_URL}/analyze`, {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify(payload),
  });
  return parseJsonResponse(response);
}

export async function fetchGitHubRepoInfo(repo) {
  const params = new URLSearchParams({ repo });
  const response = await fetch(`${API_BASE_URL}/github/repo?${params.toString()}`);
  return parseJsonResponse(response);
}

export async function analyzeGitHubRepository(payload) {
  const response = await fetch(`${API_BASE_URL}/github/analyze-repo`, {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify(payload),
  });
  return parseJsonResponse(response);
}

export async function fetchGitHubPulls(repo, state = "open") {
  const params = new URLSearchParams({ repo, state });
  const response = await fetch(`${API_BASE_URL}/github/pulls?${params.toString()}`);
  return parseJsonResponse(response);
}

export async function analyzeGitHubPullRequest(payload) {
  const response = await fetch(`${API_BASE_URL}/github/analyze`, {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify(payload),
  });
  return parseJsonResponse(response);
}
