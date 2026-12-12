const configuredBase = import.meta.env.VITE_API_BASE_URL;
const API_BASE_URL =
  configuredBase !== undefined && configuredBase !== ""
    ? configuredBase.replace(/\/+$/, "")
    : import.meta.env.DEV
      ? "http://127.0.0.1:8000"
      : "";

const DEFAULT_METADATA_TIMEOUT_MS = 15000;
const DEFAULT_ANALYSIS_TIMEOUT_MS = 75000;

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

async function fetchWithTimeout(
  url,
  options = {},
  {
    timeoutMs = DEFAULT_METADATA_TIMEOUT_MS,
    signal,
    timeoutMessage = "Request timed out waiting for the REACH backend.",
  } = {}
) {
  const controller = new AbortController();
  let timedOut = false;

  const onExternalAbort = () => controller.abort();
  if (signal) {
    if (signal.aborted) {
      const cancelError = new Error("Analysis cancelled.");
      cancelError.name = "CancelledError";
      throw cancelError;
    }
    signal.addEventListener("abort", onExternalAbort, { once: true });
  }

  const timerId = setTimeout(() => {
    timedOut = true;
    controller.abort();
  }, timeoutMs);

  try {
    const response = await fetch(url, {
      ...options,
      signal: controller.signal,
    });
    return await parseJsonResponse(response);
  } catch (err) {
    if (err?.name === "AbortError") {
      if (timedOut) {
        const timeoutErr = new Error(timeoutMessage);
        timeoutErr.name = "TimeoutError";
        throw timeoutErr;
      }
      const cancelErr = new Error("Analysis cancelled by user.");
      cancelErr.name = "CancelledError";
      throw cancelErr;
    }
    if (err instanceof TypeError) {
      throw new Error(
        "Unable to reach the REACH backend server. Verify FastAPI is running and responsive."
      );
    }
    throw err;
  } finally {
    clearTimeout(timerId);
    if (signal) {
      signal.removeEventListener("abort", onExternalAbort);
    }
  }
}

export async function fetchHealth() {
  return fetchWithTimeout(`${API_BASE_URL}/health`, {}, { timeoutMs: 5000 });
}

export async function fetchConfig() {
  return fetchWithTimeout(`${API_BASE_URL}/config`, {}, { timeoutMs: 8000 });
}

export async function fetchRepositories() {
  return fetchWithTimeout(`${API_BASE_URL}/repositories`);
}

export async function fetchBranches(repoPath) {
  const params = new URLSearchParams({ repo_path: repoPath });
  return fetchWithTimeout(`${API_BASE_URL}/branches?${params.toString()}`);
}

export async function analyzeImpact(payload, requestOptions = {}) {
  return fetchWithTimeout(
    `${API_BASE_URL}/analyze`,
    {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify(payload),
    },
    {
      timeoutMs: requestOptions.timeoutMs ?? DEFAULT_ANALYSIS_TIMEOUT_MS,
      signal: requestOptions.signal,
      timeoutMessage:
        "Local repository analysis timed out waiting for the backend. Try a narrower revision range.",
    }
  );
}

export async function fetchGitHubRepoInfo(repo) {
  const params = new URLSearchParams({ repo });
  return fetchWithTimeout(`${API_BASE_URL}/github/repo?${params.toString()}`, {}, {
    timeoutMs: 20000,
    timeoutMessage: "Timed out loading GitHub repository metadata and branches.",
  });
}

export async function analyzeGitHubRepository(payload, requestOptions = {}) {
  return fetchWithTimeout(
    `${API_BASE_URL}/github/analyze-repo`,
    {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify(payload),
    },
    {
      timeoutMs: requestOptions.timeoutMs ?? DEFAULT_ANALYSIS_TIMEOUT_MS,
      signal: requestOptions.signal,
      timeoutMessage:
        "GitHub repository analysis timed out after 75s. Check backend logs or try comparing closer commits.",
    }
  );
}

export async function fetchGitHubPulls(repo, state = "open") {
  const params = new URLSearchParams({ repo, state });
  return fetchWithTimeout(`${API_BASE_URL}/github/pulls?${params.toString()}`, {}, {
    timeoutMs: 20000,
    timeoutMessage: "Timed out loading GitHub pull requests.",
  });
}

export async function analyzeGitHubPullRequest(payload, requestOptions = {}) {
  return fetchWithTimeout(
    `${API_BASE_URL}/github/analyze`,
    {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify(payload),
    },
    {
      timeoutMs: requestOptions.timeoutMs ?? DEFAULT_ANALYSIS_TIMEOUT_MS,
      signal: requestOptions.signal,
      timeoutMessage:
        "GitHub pull request analysis timed out after 75s. Check backend logs or repository size.",
    }
  );
}
