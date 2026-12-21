# GitHub Repository Analyser

A small web app that reads a **public** GitHub repository and reports its structure,
tests, CI workflows, manifests and dependencies, plus an AI code review from
[Groq](https://console.groq.com) (free tier).

After each analysis the page has these tabs:

- **Overview**: headline stats, a health checklist and file types.
- **AI review**: the Groq review, with copy, download and *Post as issue* buttons.
- **Issues** and **Pull requests**: the 10 most recently updated open ones, with
  *New issue* and *Open a PR* buttons that open GitHub's own forms.
- **Actions**: every GitHub Actions workflow and the result of its latest run.
- **Contributors**: the top 30 contributors by commit count.
- **Structure** and **Raw data**: the detailed facts and the full JSON report.

- `analyser.py`: the analysis logic. It also runs on its own from the command line.
- `app.py`: a FastAPI server with a JSON API (`POST /api/analyze`) and the web page.
- `static/`: the web page (plain HTML, CSS and JS; no build step).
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
```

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

## Settings (environment variables)

| Variable | Default | Purpose |
| --- | --- | --- |
| `GROQ_API_KEY` | none | Enables the AI review. Without it, only facts are shown. |
| `GROQ_MODEL` | `openai/gpt-oss-120b` | Any model id listed at https://console.groq.com/docs/models |
| `GITHUB_TOKEN` | none | Raises the GitHub API limit from 60 to 5,000 requests per hour. |
| `RATE_LIMIT_PER_MINUTE` | `5` | Analyses per visitor IP per minute, to protect your Groq quota. |
| `CACHE_SECONDS` | `600` | How long a result is reused for the same repository. |

## Security notes

- Keys live only in `.env` locally and in Render's environment settings, never in Git.
  If a key is ever pasted somewhere public, revoke it and make a new one.
- Repository content is sent to Groq for the review, and the prompt tells the model to
  treat it as untrusted. The page escapes all model output before showing it.
- Only public repositories are read.

