# REACH — 90-Second Live Demonstration Script

**Live URL:** https://reach-impact-analyzer.onrender.com  
**Pre-Demo Tip (30 seconds before presenting):** Open `/health` or refresh https://reach-impact-analyzer.onrender.com in a browser tab so the Render free-tier container wakes up from any 15-minute idle sleep *before* your timer starts.

---

### `0:00 – 0:15` | Hook & Problem Statement
- **Show:** The live REACH dashboard at `https://reach-impact-analyzer.onrender.com` with `Backend: Online` in the top right.
- **Say:**
  > "When you run `git diff`, you see which lines changed—but not which API routes, downstream callers, or tests are affected. **REACH** solves that for any public GitHub repository or Pull Request right in the browser, across Python, JavaScript, TypeScript, and Java—without ever installing dependencies or executing untrusted code."

---

### `0:15 – 0:40` | Live Multi-Language Analysis (`Pdas2506/reach` or `pallets/itsdangerous`)
- **Action:**
  1. In **Repository Comparison**, paste `https://github.com/pallets/itsdangerous` (Wait for branches/metadata chips to appear).
  2. Set **Base** to `7f4dcf8~1` and **Target** to `7f4dcf8`, then click **Analyze Repository**.
- **Say:**
  > "Behind the scenes, REACH validates the URL against SSRF, runs a hardened `--no-checkout` shallow clone into an isolated temporary folder, reads source blobs directly from Git via `git cat-file --batch`, parses ASTs, builds a NetworkX call-and-inheritance graph, and cleans up the temp folder."
- **Point out on Overview tab:**
  - **Summary strip:** `5` changed symbols (`2` functions, `3` classes), `2` affected application functions (automatically separating test fixtures from app code), `4` statically reachable tests, and `1` changed function (`_lazy_sha1`) flagged with **no detected static test connection**.
  - **Detected Languages panel:** Shows `Python` running `AST + Graph` alongside `RST`/`YAML` running `File Diff`.

---

### `0:40 – 0:65` | Explainable Interactive Graph & PR Report Export
- **Action:**
  1. Click the **Impact Graph** tab.
  2. Click a node such as `src/itsdangerous/timed.py::TimestampSigner` or `tests/test_itsdangerous/test_signer.py::test_algorithm` to open the **Selected Node** inspector.
  3. Click **Review Report**, toggle **PR Review Comment**, and point to **Copy** / **Download (.md)**.
- **Say:**
  > "Every edge in this dependency graph carries source-line evidence—like subclassing `Signer` or importing across a `src/` package re-export—so reviewers understand *why* something is flagged. And we deliberately call this **static test reachability**, not runtime coverage. From here, reviewers can copy a sanitized PR comment or download the full Markdown report."

---

### `0:65 – 0:80` | Universal File-Level Fallback (`monojitgoswami69/monojitgoswami69`)
- **Action:**
  1. Paste `https://github.com/monojitgoswami69/monojitgoswami69`, keep `main~1` -> `main`, and click **Analyze Repository**.
- **Say:**
  > "What if someone submits a repository with zero supported programming languages—just Markdown, YAML, SVGs, and binary WebP images? Instead of rejecting it, REACH inspects all revisions, reports detected asset types, and generates a universal file-level diff summary with zero AST errors."

---

### `0:80 – 0:90` | Security, Testing & Wrap-Up
- **Say:**
  > "REACH separates `public` hosting from `local` dev—blocking arbitrary server filesystem paths with `HTTP 403`, rate-limiting requests, enforcing analysis timeouts, and verifying everything with **114 backend tests**, **6 frontend tests**, and a **3-job GitHub Actions CI + Docker smoke pipeline** running live on Render."
