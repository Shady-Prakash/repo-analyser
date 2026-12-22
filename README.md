# GitHub Repository Analyser

A small web app that reads a **public** GitHub repository and reports its structure,
tests, CI workflows, manifests and dependencies, plus an AI code review from
[Groq](https://console.groq.com) (free tier).

After each analysis the page has these tabs:

- **Overview**: headline stats, a health checklist and file types.
- **AI review**: the Groq review, with copy, download and *Post as issue* buttons.
- **Fix with AI**: finds bugs, security vulnerabilities and code quality problems in the
  main source files, suggests small fixes you can review as diffs, and opens a pull request
  with the fixes you pick (see below).
- **Issues** and **Pull requests**: the 10 most recently updated open ones, with
  *New issue* and *Open a PR* buttons that open GitHub's own forms.
- **Actions**: every GitHub Actions workflow and the result of its latest run.
- **Contributors**: the top 30 contributors by commit count.
- **Structure** and **Raw data**: the detailed facts and the full JSON report.
- **Settings → Usage** (signed-in users, from the profile menu): for every AI model in the
  chain, today's tokens used, the daily token limit and what's left, plus requests, the
  per-minute allowance, your own share and the last 7 days.

- `analyser.py`: the analysis logic. It also runs on its own from the command line.
- `app.py`: a FastAPI server with a JSON API (`POST /api/analyze`) and the web page.
- `usage.py`: counts AI tokens per model and per signed-in user, and learns the limits Groq reports.
- `frontend/`: the web page, a React app built with Vite (`src/components`, `src/pages`,
  `src/hooks`, `src/lib`).
- `static/app/`: the built page that the server serves. It's committed, so deploying needs no Node.
- `render.yaml`: one-click deployment to Render's free plan.

## Run locally

```bash
python3 -m venv .venv && source .venv/bin/activate
pip install -r requirements-dev.txt
cp .env.example .env        # then put your Groq key in .env
uvicorn app:app --reload
```

Open http://127.0.0.1:8000. API docs are at `/api/docs`.

Command line, without the web app:

```bash
python analyser.py expressjs/express
python analyser.py https://github.com/expressjs/express --no-ai --json report.json
```

Tests:

```bash
pytest
cd frontend && npm test
```

### Changing the web page

The page is a React app in `frontend/`. After editing it, rebuild and commit `static/app/` too:

```bash
cd frontend
npm install        # once
npm run build      # writes ../static/app
```

While working on it, `npm run dev` serves it at http://localhost:5173 with instant reloads,
passing `/api` and `/auth` calls to the Python server on port 8000.

## Deploy for free on Render

Render's free web service builds straight from your GitHub repository, gives you an
`https://<name>.onrender.com` address with HTTPS, and redeploys on every push to `main`.

1. **Push this folder to a new GitHub repository.**
   ```bash
   git init && git add . && git commit -m "Initial commit"
   git branch -M main
   git remote add origin https://github.com/<you>/repo-analyser.git
   git push -u origin main
   ```
   Check that `.env` is **not** in the commit (`.gitignore` already excludes it).
2. **Get a Groq key** at https://console.groq.com/keys (free).
3. **Optional but recommended: a GitHub token.** Without one, the GitHub API allows 60
   requests per hour per IP, and Render's free servers share IPs. Create a
   [fine-grained token](https://github.com/settings/personal-access-tokens/new) with
   *Public repositories (read-only)* access and no other permissions.
4. **Create the service on Render.** Sign in at https://render.com with GitHub, choose
   **New → Blueprint**, pick your repository, and Render reads `render.yaml`. When asked,
   paste `GROQ_API_KEY` (and `GITHUB_TOKEN` if you made one). Click **Apply**.
5. When the deploy finishes, open the `onrender.com` URL. The GitHub Actions workflow in
   `.github/workflows/ci.yml` runs the tests on every push.

### Free-plan limits to know

- The service **sleeps after 15 minutes without traffic**. The first visit after that
  takes about a minute to wake it up.
- Free instances have 512 MB RAM and a monthly allowance of free instance hours; check Render's pricing page for current limits.
- The in-memory cache and rate limit reset when the service restarts or sleeps.

## Fix with AI and open a pull request

1. **Analyse** a repository, open the **Fix with AI** tab and click *Find issues and suggest fixes*.
   The AI reads a few of the main source files (entry points first) and reports findings by
   severity (high, medium, low) and kind (security, bug, quality).
2. **Review** each suggested change as a diff and untick any you don't want. Every fix is an
   exact text replacement that must match the file once; fixes that don't match, or that touch
   the same lines as another selected fix, are left out instead of guessed at.
3. **Open a pull request.** Sign in with GitHub. Repo Analyser creates a branch named
   `repo-analyser/fixes-<date>`, commits the selected fixes, and opens a pull request from your
   account. If you can't push to the repository, it forks it to your account first. Nothing is
   merged: the maintainers review it.

### How the review is made more reliable

- **Pattern scanner.** Before the AI is asked, a fast scanner reads up to 60 source files
  (12 without `GITHUB_TOKEN`) and flags well-known risks: SQL built from strings, shell
  commands, `eval`, raw HTML rendering, unsafe deserialisation, TLS checks turned off,
  credentials in code and more. It's a hint, not a verdict.
- **Riskiest files first.** The AI reads the files with the most scanner hits and the riskiest
  names (auth, API routes, database, payments). Large files are sent as excerpts around the
  flagged lines instead of being skipped, and the AI gets a list of the repo's other files.
- **Syntax check.** Every fix, and every combination of fixes in one pull request, is parsed
  with tree-sitter (Python, JavaScript, TypeScript/TSX, Go, Rust, Java and more). A fix that
  would break the file's syntax is left out.
- **Double-check.** A second AI pass reviews each fix's diff and marks it *double-checked*,
  *check carefully* (left unticked), or rejects it. It also flags fixes that change behaviour.
  If the AI is busy, fixes are shown as not double-checked instead of being hidden.
- **Also worth a look.** Scanner hits the AI didn't report are listed separately.

It still doesn't run the code or its tests: the pull request says so, and the repository's
own CI runs on it as usual.

Nothing is written to GitHub until you click *Open pull request*. The fixes are rebuilt on the
server from what the AI returned, so the browser can't change what gets committed.

### GitHub sign-in (needed for opening pull requests)

Create a GitHub OAuth app at https://github.com/settings/applications/new:

| Field | Local | Render |
| --- | --- | --- |
| Homepage URL | `http://127.0.0.1:8000` | `https://repo-analyser-j9xb.onrender.com` |
| Authorization callback URL | `http://127.0.0.1:8000/auth/callback` | `https://repo-analyser-j9xb.onrender.com/auth/callback` |

An OAuth app has one callback URL, so make one app for local use and one for Render. Click
**Generate a new client secret**, then set `GITHUB_CLIENT_ID`, `GITHUB_CLIENT_SECRET` and
`PUBLIC_URL` in `.env` (local) or the service's **Environment** settings (Render).
The live site is https://repo-analyser-j9xb.onrender.com, so its OAuth app uses `https://repo-analyser-j9xb.onrender.com/auth/callback`.

The app asks for the `public_repo` scope: enough to fork public repositories and open pull
requests, and nothing on private ones. Sign-ins are kept in the server's memory for 8 hours and
are lost when the server restarts or the free Render instance sleeps; just sign in again.

### When the AI hits its limit: automatic fallback

Each request tries these models in order and moves to the next one when a model
returns a rate-limit error (HTTP 429):

1. **Groq `openai/gpt-oss-120b`** (`GROQ_MODEL`), the main model.
2. **Groq `openai/gpt-oss-20b`** (`GROQ_FALLBACK_MODEL`). Groq counts limits per model,
   so this keeps working when the main model's quota is used up. Same key, no setup.
3. **Ollama**, if you set it up:
   - **Ollama Cloud** works on Render too: create a key at https://ollama.com/settings/keys
     and set `OLLAMA_API_KEY`. The model defaults to `gpt-oss:120b`.
   - **Ollama on your computer** works for local runs only: install Ollama, run
     `ollama pull gpt-oss:20b` (needs about 16 GB of memory), and set
     `OLLAMA_BASE_URL=http://localhost:11434`. Render's free plan can't run it.

A model that reports a rate limit is skipped until its wait is over, so no quota is wasted.
The page shows which model answered, with a *backup model* badge when it wasn't the main one.
Only when every model is rate limited does the page show a countdown to when the AI is ready.
A real error from the main model (wrong key or model name) is shown as-is rather than hidden
by a fallback. Run `python analyser.py --check-ai` to see the order in use.

### Groq limits

Groq's free plan allows about 8,000 tokens per minute for `openai/gpt-oss-120b`, counting the
code sent and the answer. The defaults (up to 4 files, 11 KB of code) fit that, and leave time
for about one review per minute. On a paid plan, raise `FIX_MAX_FILES`, `FIX_MAX_FILE_BYTES`,
`FIX_MAX_TOTAL_BYTES` and `FIX_MAX_OUTPUT_TOKENS`.

## Settings (environment variables)

All settings are read in one place, `config.py`. A value set in the environment (for example
Render's **Environment** settings) wins; otherwise the project's `.env` is used, re-read
whenever it changes; otherwise the default in `config.py`. No other file hard-codes a model
name or a service address.

| Variable | Default | Purpose |
| --- | --- | --- |
| `GROQ_API_KEY` | none | Enables the AI review. Without it, only facts are shown. |
| `GROQ_MODEL` | `openai/gpt-oss-120b` | Any model id listed at https://console.groq.com/docs/models |
| `GROQ_FALLBACK_MODEL` | `openai/gpt-oss-20b` | Groq model tried when the main one is rate limited. `none` turns it off. |
| `OLLAMA_API_KEY` | none | Ollama Cloud key; adds Ollama as the last fallback. |
| `OLLAMA_BASE_URL` | none | A local Ollama, e.g. `http://localhost:11434`; adds it as the last fallback. |
| `OLLAMA_MODEL` | `gpt-oss:120b` (cloud), `gpt-oss:20b` (local) | Ollama model to use. |
| `GITHUB_TOKEN` | none | Raises the GitHub API limit from 60 to 5,000 requests per hour. |
| `RATE_LIMIT_PER_MINUTE` | `5` | Analyses per visitor IP per minute, to protect your Groq quota. |
| `CACHE_SECONDS` | `600` | How long a result is reused for the same repository. |
| `GITHUB_CLIENT_ID`, `GITHUB_CLIENT_SECRET` | none | GitHub OAuth app, for signing in to open pull requests. |
| `PUBLIC_URL` | `https://repo-analyser-j9xb.onrender.com` (in `render.yaml`) | The site's address, used for the GitHub sign-in callback. |
| `FIX_RATE_LIMIT_PER_MINUTE` | `3` | AI fix reviews per visitor IP per minute. |
| `FIX_SCAN_FILES` | `60` (`12` without `GITHUB_TOKEN`) | Files the pattern scanner reads. |
| `FIX_DOUBLE_CHECK` | `on` | `off` skips the second AI pass. |
| `PR_RATE_LIMIT_PER_MINUTE` | `3` | Pull requests per visitor IP per minute. |
| `USAGE_DAILY_TOKEN_LIMITS` | `openai/gpt-oss-120b=200000, openai/gpt-oss-20b=200000` | Daily token limits shown on the Usage page. Groq doesn't send these in its headers; when it refuses a request it states the real limit, which then replaces these. |
| `USAGE_FILE` | `.data/usage.json` | Where today's token counts are kept, so a restart doesn't zero them. On Render's free plan the disk is wiped when the server sleeps or redeploys, so counts start again from zero then. |

## Security notes

- Keys live only in `.env` locally and in Render's environment settings, never in Git.
  If a key is ever pasted somewhere public, revoke it and make a new one.
- Repository content is sent to Groq for the review, and the prompt tells the model to
  treat it as untrusted. The page escapes all model output before showing it.
- Only public repositories are read.

