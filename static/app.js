"use strict";

const $ = (id) => document.getElementById(id);
const EXAMPLES = ["expressjs/express", "pallets/flask", "gin-gonic/gin"];
const RECENT_KEY = "repo-analyser.recent";
const REPO_PATTERN = /^[\w-]+\/[\w.-]+$/;

const els = {
  form: $("form"), field: $("field"), repo: $("repo"), hint: $("hint"),
  submit: $("submit"), useAi: $("use_ai"), samples: $("include_samples"),
  loading: $("loading"), steps: $("steps"), elapsed: $("elapsed"),
  error: $("error"), result: $("result"), toast: $("toast"),
};
const HINT_DEFAULT = els.hint.innerHTML;

let lastReport = null;
let lastRequest = null;
let controller = null;
let timers = [];

/* ---------- helpers ---------- */

function escapeHtml(text) {
  return String(text ?? "").replace(/[&<>"']/g, (c) => ({
    "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;",
  })[c]);
}

function normaliseRepo(value) {
  let v = String(value || "").trim().replace(/\/+$/, "").replace(/\.git$/, "");
  v = v.replace(/^(https?:\/\/)?(www\.)?github\.com\//i, "");
  // Accept deep links such as owner/repo/tree/main/src
  const parts = v.split("/");
  if (parts.length > 2) v = parts.slice(0, 2).join("/");
  return v;
}

function toast(message) {
  els.toast.textContent = message;
  els.toast.classList.add("show");
  clearTimeout(toast.timer);
  toast.timer = setTimeout(() => els.toast.classList.remove("show"), 2200);
}

async function copyText(text, message) {
  try {
    await navigator.clipboard.writeText(text);
    toast(message);
  } catch {
    toast("Copy failed. Select the text and copy it manually.");
  }
}

function downloadFile(name, content, type) {
  const blob = new Blob([content], { type });
  const a = document.createElement("a");
  a.href = URL.createObjectURL(blob);
  a.download = name;
  document.body.appendChild(a);
  a.click();
  a.remove();
  setTimeout(() => URL.revokeObjectURL(a.href), 1000);
}

function relativeTime(iso) {
  if (!iso) return "—";
  const days = Math.floor((Date.now() - new Date(iso).getTime()) / 86400000);
  if (days < 1) return "today";
  if (days < 30) return `${days}d ago`;
  if (days < 365) return `${Math.floor(days / 30)}mo ago`;
  return `${(days / 365).toFixed(1)}y ago`;
}

function compact(n) {
  if (n === null || n === undefined) return "—";
  return Intl.NumberFormat("en", { notation: "compact" }).format(n);
}

/* ---------- Markdown (escape first, so model output can't inject HTML) ---------- */

function inline(text) {
  return escapeHtml(text)
    .replace(/`([^`]+)`/g, "<code>$1</code>")
    .replace(/\*\*([^*]+)\*\*/g, "<strong>$1</strong>")
    .replace(/(^|[^*\w])\*([^*\s][^*]*)\*/g, "$1<em>$2</em>")
    .replace(/&lt;br\s*\/?&gt;/gi, "<br>");
}

function renderMarkdown(md) {
  const lines = String(md || "").replace(/\r\n/g, "\n").split("\n");
  const out = [];
  const isList = (l) => /^\s*([-*+]|\d+[.)])\s+/.test(l);
  const isTable = (l) => /^\s*\|.*\|\s*$/.test(l);
  let i = 0;
  while (i < lines.length) {
    const line = lines[i];
    if (/^\s*```/.test(line)) {
      const code = [];
      i++;
      while (i < lines.length && !/^\s*```/.test(lines[i])) code.push(lines[i++]);
      i++;
      out.push(`<pre><code>${escapeHtml(code.join("\n"))}</code></pre>`);
    } else if (/^#{1,6}\s+/.test(line)) {
      const [, hashes, text] = line.match(/^(#{1,6})\s+(.*)$/);
      const level = hashes.length <= 2 ? 3 : 4;
      out.push(`<h${level}>${inline(text.replace(/#+\s*$/, ""))}</h${level}>`);
      i++;
    } else if (isTable(line)) {
      const rows = [];
      while (i < lines.length && isTable(lines[i])) rows.push(lines[i++]);
      const cells = (r) => r.trim().replace(/^\||\|$/g, "").split("|").map((c) => c.trim());
      const body = rows.filter((r) => !/^\s*\|[\s:|-]+\|\s*$/.test(r));
      const [head, ...rest] = body;
      out.push("<table><thead><tr>" + cells(head).map((c) => `<th>${inline(c)}</th>`).join("") +
        "</tr></thead><tbody>" +
        rest.map((r) => "<tr>" + cells(r).map((c) => `<td>${inline(c)}</td>`).join("") + "</tr>").join("") +
        "</tbody></table>");
    } else if (isList(line)) {
      const ordered = /^\s*\d/.test(line);
      const items = [];
      while (i < lines.length && (isList(lines[i]) || /^\s{2,}\S/.test(lines[i]))) {
        if (isList(lines[i])) items.push(lines[i].replace(/^\s*([-*+]|\d+[.)])\s+/, ""));
        else items[items.length - 1] += " " + lines[i].trim();
        i++;
      }
      const tag = ordered ? "ol" : "ul";
      out.push(`<${tag}>${items.map((it) => `<li>${inline(it)}</li>`).join("")}</${tag}>`);
    } else if (/^>\s?/.test(line)) {
      const quote = [];
      while (i < lines.length && /^>\s?/.test(lines[i])) quote.push(lines[i++].replace(/^>\s?/, ""));
      out.push(`<blockquote>${inline(quote.join(" "))}</blockquote>`);
    } else if (line.trim() === "" || /^\s*([-*_])\1{2,}\s*$/.test(line)) {
      i++;
    } else {
      const para = [];
      while (i < lines.length && lines[i].trim() !== "" &&
             !/^(#{1,6}\s|\s*```|>)/.test(lines[i]) && !isList(lines[i]) && !isTable(lines[i])) {
        para.push(lines[i++]);
      }
      out.push(`<p>${inline(para.join(" "))}</p>`);
    }
  }
  return out.join("\n");
}

/* ---------- recent + examples ---------- */

function getRecent() {
  try { return JSON.parse(localStorage.getItem(RECENT_KEY)) || []; } catch { return []; }
}

function saveRecent(repo) {
  const list = [repo, ...getRecent().filter((r) => r.toLowerCase() !== repo.toLowerCase())].slice(0, 6);
  try { localStorage.setItem(RECENT_KEY, JSON.stringify(list)); } catch { /* private mode */ }
  renderChips();
}

function chip(repo) {
  const b = document.createElement("button");
  b.type = "button";
  b.className = "chip";
  b.textContent = repo;
  b.addEventListener("click", () => { els.repo.value = repo; start(); });
  return b;
}

function renderChips() {
  $("examples").replaceChildren(...EXAMPLES.map(chip));
  const recent = getRecent();
  $("recent-wrap").hidden = recent.length === 0;
  $("recent").replaceChildren(...recent.map(chip));
}

$("clear-recent").addEventListener("click", () => {
  try { localStorage.removeItem(RECENT_KEY); } catch { /* ignore */ }
  renderChips();
});

/* ---------- states ---------- */

function show(section) {
  for (const id of ["loading", "error", "result"]) $(id).hidden = id !== section;
}

function clearTimers() {
  timers.forEach(clearTimeout);
  clearInterval(timers.interval);
  timers = [];
}

function startProgress(repo, useAi, samples) {
  const steps = [
    ["Fetching repository details", 0],
    ["Scanning the file tree", 1200],
    ...(samples ? [["Reading key files", 2800]] : []),
    ...(useAi ? [["Writing the AI review", samples ? 5000 : 3000]] : []),
  ];
  $("loading-repo").textContent = repo;
  els.steps.innerHTML = steps.map(([label]) => `<li>${escapeHtml(label)}</li>`).join("");
  const items = [...els.steps.children];
  steps.forEach(([, at], idx) => {
    timers.push(setTimeout(() => {
      items.forEach((li, j) => {
        li.classList.toggle("done", j < idx);
        li.classList.toggle("active", j === idx);
      });
    }, at));
  });
  const began = Date.now();
  els.elapsed.textContent = "0";
  timers.interval = setInterval(() => {
    els.elapsed.textContent = Math.round((Date.now() - began) / 1000);
  }, 500);
  show("loading");
}

function setBusy(busy) {
  els.submit.disabled = busy;
  els.submit.classList.toggle("busy", busy);
  els.submit.querySelector(".btn-label").textContent = busy ? "Analysing" : "Analyse";
}

function friendlyError(status, detail) {
  const text = detail || "Unknown error.";
  if (status === 0) return ["Couldn't reach the server",
    "Check your connection. On free hosting the server sleeps when idle, so the first request can take up to a minute. Try again."];
  if (status === 400) return ["That doesn't look like a GitHub repository", "Use the form owner/repo, for example expressjs/express."];
  if (status === 429) return ["Too many requests", "Wait a minute before analysing another repository."];
  if (/rate limit/i.test(text)) return ["GitHub's rate limit was reached",
    "GitHub allows a limited number of requests per hour. Try again later. If you run this server, set GITHUB_TOKEN to raise the limit."];
  if (/404/.test(text)) return ["Repository not found", "Check the spelling, and that the repository is public."];
  if (/empty/i.test(text)) return ["This repository looks empty", "There are no files to analyse yet."];
  return ["Something went wrong", "Try again in a moment."];
}

function showError(status, detail) {
  const [title, hint] = friendlyError(status, detail);
  $("error-title").textContent = title;
  $("error-text").textContent = status === 0 ? "" : detail || "";
  $("error-hint").textContent = hint;
  show("error");
  $("retry").focus();
}

/* ---------- validation + submit ---------- */

function validate() {
  const repo = normaliseRepo(els.repo.value);
  const ok = REPO_PATTERN.test(repo) && !/\/\.\.?$/.test(repo);
  els.field.classList.toggle("invalid", !ok && els.repo.value.trim() !== "");
  if (!ok) {
    els.hint.className = "hint error";
    els.hint.textContent = els.repo.value.trim()
      ? "Enter a repository as owner/repo or a github.com URL."
      : "Enter a repository to analyse.";
    els.repo.setAttribute("aria-invalid", "true");
    return null;
  }
  els.hint.className = "hint";
  els.hint.innerHTML = HINT_DEFAULT;
  els.repo.removeAttribute("aria-invalid");
  return repo;
}

els.repo.addEventListener("input", () => {
  if (els.field.classList.contains("invalid")) validate();
});

async function start() {
  const repo = validate();
  if (!repo) { els.repo.focus(); return; }
  if (controller) controller.abort();
  controller = new AbortController();

  const body = { repository: repo, use_ai: els.useAi.checked && !els.useAi.disabled, include_samples: els.samples.checked };
  lastRequest = body;
  setBusy(true);
  clearTimers();
  startProgress(repo, body.use_ai, body.include_samples);
  $("loading").scrollIntoView({ block: "nearest" });

  let status = 0;
  try {
    const response = await fetch("/api/analyze", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify(body),
      signal: controller.signal,
    });
    status = response.status;
    const data = await response.json().catch(() => ({}));
    if (!response.ok) {
      showError(status, typeof data.detail === "string" ? data.detail : "");
      return;
    }
    lastReport = data;
    render(data);
    saveRecent(data.facts.repository);
    const url = new URL(location.href);
    url.searchParams.set("repo", data.facts.repository);
    history.replaceState(null, "", url);
    if (data.cached) toast("Shown from cache");
  } catch (err) {
    if (err.name === "AbortError") { show(lastReport ? "result" : null); return; }
    showError(0, "");
  } finally {
    clearTimers();
    setBusy(false);
    controller = null;
  }
}

els.form.addEventListener("submit", (e) => { e.preventDefault(); start(); });

/* Re-run an analysis with the AI review on, then show the review. */
async function runAnalysis(repo) {
  els.repo.value = repo;
  if (!els.useAi.disabled) els.useAi.checked = true;
  await start();
  if (lastReport && lastReport.ai_ok) selectTab("tab-review", false);
}
$("cancel").addEventListener("click", () => controller && controller.abort());
$("retry").addEventListener("click", () => {
  if (lastRequest) els.repo.value = lastRequest.repository;
  start();
});

document.addEventListener("keydown", (e) => {
  const typing = /^(INPUT|TEXTAREA|SELECT)$/.test(document.activeElement.tagName);
  if (e.key === "/" && !typing) { e.preventDefault(); els.repo.focus(); els.repo.select(); }
  if (e.key === "Escape" && controller) controller.abort();
});

/* ---------- results ---------- */

function codeList(values) {
  if (!values || values.length === 0) return '<span class="muted">None found</span>';
  return values.map((v) => `<code>${escapeHtml(Array.isArray(v) ? v.join(" = ") : v)}</code>`).join("");
}

function render(report) {
  const f = report.facts;
  $("r-title").textContent = f.repository;
  $("r-desc").textContent = f.description || "No description provided.";
  $("r-link").href = f.url || `https://github.com/${f.repository}`;

  const badges = [];
  if (f.primary_language) badges.push(["", f.primary_language]);
  if (f.archived) badges.push(["warn", "Archived"]);
  if (f.partial_tree) badges.push(["warn", "Partial file list"]);
  if (report.cached) badges.push(["", "Cached"]);
  $("r-badges").innerHTML = badges.map(([cls, t]) => `<span class="badge ${cls}">${escapeHtml(t)}</span>`).join("");

  $("r-stats").innerHTML = [
    ["Stars", compact(f.stars)],
    ["Forks", compact(f.forks)],
    ["Files", compact(f.files_seen) + (f.partial_tree ? "+" : "")],
    ["Test files", compact(f.possible_test_files)],
    ["Last push", relativeTime(f.last_push_utc)],
    ["License", f.license || "None"],
  ].map(([k, v]) => `<div><dt>${escapeHtml(k)}</dt><dd>${escapeHtml(v)}</dd></div>`).join("");

  // Health checklist
  const recentPush = f.last_push_utc && (Date.now() - new Date(f.last_push_utc)) < 365 * 86400000;
  const checks = [
    [f.root_readmes?.length > 0, "README", f.root_readmes?.[0] || "No README at the root"],
    [f.possible_test_files > 0, "Tests", f.possible_test_files > 0 ? `${f.possible_test_files} likely test files, e.g. ${f.test_examples[0]}` : "No test files detected"],
    [f.workflow_examples?.length > 0, "Continuous integration", f.workflow_examples?.[0] || "No GitHub Actions workflows"],
    [Boolean(f.license), "License", f.license || "No license detected"],
    [f.manifest_examples?.length > 0, "Dependency manifest", f.manifest_examples?.slice(0, 3).join(", ") || "No manifest found"],
    [recentPush && !f.archived, "Actively maintained", f.archived ? "Archived" : `Last push ${relativeTime(f.last_push_utc)}`],
  ];
  $("r-checklist").innerHTML = checks.map(([ok, label, detail]) => `
    <li><span class="check ${ok ? "yes" : "no"}" aria-hidden="true">${ok ? "✓" : "!"}</span>
      <div><strong>${escapeHtml(label)}<span class="sr-only">: ${ok ? "yes" : "missing"}</span></strong>
      <span class="muted">${escapeHtml(detail)}</span></div></li>`).join("");

  // Extensions as bars
  const exts = Object.entries(f.common_extensions || {}).sort((a, b) => b[1] - a[1]).slice(0, 7);
  const max = Math.max(1, ...exts.map(([, n]) => n));
  $("r-langs").innerHTML = exts.length
    ? exts.map(([ext, n]) => `<div class="bar-row"><code>${escapeHtml(ext)}</code>
        <div class="bar" role="img" aria-label="${escapeHtml(ext)}: ${n} files"><span style="width:${(n / max) * 100}%"></span></div>
        <span class="n">${n}</span></div>`).join("")
    : '<p class="muted">No file extensions found.</p>';

  // Review
  $("r-model").innerHTML = report.model && report.ai_ok
    ? `Generated by ${escapeHtml(report.model)}${fallbackBadge(report.ai_fallback)}` : "";
  stopAiWait($("r-review"));
  const reviewWait = !report.ai_ok && report.ai_wait ? rememberAiWait(report.ai_wait) : null;
  if (reviewWait) {
    showAiWait($("r-review"), reviewWait, {
      what: "The AI review",
      onRetry: () => runAnalysis(f.repository),
    });
  } else {
    $("r-review").innerHTML = report.ai_ok
      ? renderMarkdown(report.review)
      : `<p class="notice">${escapeHtml(report.review)}</p>`;
  }
  $("copy-review").hidden = $("download-md").hidden = $("review-issue").hidden = !report.ai_ok;
  if (report.ai_ok) $("review-issue").href = reviewIssueUrl(f.repository, report.review);

  resetLists(f.repository, report.activity || {});
  $("tab-review").textContent = report.ai_ok ? "AI review" : reviewWait ? "AI review (paused)" : "AI review (off)";

  // Structure
  const facts = [
    ["Default branch", codeList([f.branch])],
    ["Top level", codeList(f.top_level_entries)],
    ["README", codeList(f.root_readmes)],
    ["Test examples", codeList(f.test_examples)],
    ["CI workflows", codeList(f.workflow_examples)],
    ["Manifests", codeList(f.manifest_examples)],
    ["Dependencies", codeList(f.dependencies)],
    ["Dev dependencies", codeList(f.devDependencies)],
    ["Scripts", codeList(f.scripts)],
    ["Identical files", codeList(f.identical_file_examples)],
    ["Files read", codeList(f.excerpt_paths)],
  ];
  const warnings = [...(f.sample_warnings || []), ...(f.activity_warnings || [])];
  if (warnings.length) facts.push(["Warnings", codeList(warnings)]);
  $("r-facts").innerHTML = facts.map(([k, v]) => `<dt>${escapeHtml(k)}</dt><dd>${v}</dd>`).join("");

  $("r-json").textContent = JSON.stringify(report, null, 2);

  if (fixState.repo !== f.repository) resetFix(f.repository);

  show("result");
  selectTab(report.ai_ok ? "tab-review" : "tab-overview", false);
  $("r-title").focus({ preventScroll: true });
  $("result").scrollIntoView({ block: "start" });
  restorePendingFix(f.repository);
}

/* ---------- issues and pull requests ---------- */

function reviewIssueUrl(repo, review) {
  // GitHub pre-fills a new issue from the URL; keep it under its ~8 KB URL limit.
  const title = "Repository review: suggested improvements";
  let body = review;
  const build = (text) => `https://github.com/${repo}/issues/new?title=${encodeURIComponent(title)}&body=${encodeURIComponent(text)}`;
  while (build(body).length > 7500 && body.length > 200) {
    body = body.slice(0, Math.floor(body.length * 0.85));
  }
  if (body !== review) body += "\n\n_(Review shortened to fit. Full version in Repo Analyser.)_";
  return build(body);
}

function activityItem(item, isPr) {
  const state = isPr ? `pr${item.draft ? " draft" : ""}` : "";
  const labels = (item.labels || []).map((l) => `<span class="label">${escapeHtml(l)}</span>`).join("");
  const extra = isPr
    ? (item.draft ? "<span>Draft</span>" : "") +
      (item.head && item.base ? `<span><code>${escapeHtml(item.head)}</code> → <code>${escapeHtml(item.base)}</code></span>` : "")
    : (item.comments ? `<span>💬 ${escapeHtml(item.comments)}</span>` : "");
  const safeUrl = /^https:\/\/github\.com\//.test(item.url || "") ? item.url : "#";
  return `<li>
    <span class="state ${state}" aria-hidden="true"></span>
    <div>
      <a class="title" href="${escapeHtml(safeUrl)}" target="_blank" rel="noopener noreferrer">${escapeHtml(item.title)} <span class="muted">#${escapeHtml(item.number)}</span></a>
      <div class="meta">
        <span>${isPr ? (item.draft ? "Draft PR" : "Open PR") : "Opened"} ${relativeTime(item.created_utc)} by ${escapeHtml(item.author || "unknown")}</span>
        ${extra}${labels}
      </div>
    </div>
  </li>`;
}

const RUN_LABELS = {
  success: "Passing", failure: "Failing", cancelled: "Cancelled", skipped: "Skipped",
  timed_out: "Timed out", action_required: "Needs approval", neutral: "Neutral",
  startup_failure: "Startup failure", in_progress: "Running", queued: "Queued",
  waiting: "Waiting", pending: "Pending",
};

function workflowItem(wf) {
  const run = wf.latest_run;
  const outcome = wf.state && wf.state !== "active" ? "disabled"
    : run ? (run.conclusion || run.status || "none") : "none";
  const label = outcome === "disabled" ? "Disabled" : run ? (RUN_LABELS[outcome] || outcome) : "No runs yet";
  const dot = outcome === "success" ? "success" : /failure|timed_out/.test(outcome) ? "failure" : "";
  const safe = (u) => /^https:\/\/github\.com\//.test(u || "") ? u : null;
  const link = safe(wf.url) || safe(run?.url) || "#";
  const runLink = safe(run?.url);
  const runInfo = run
    ? `<span>Last run ${relativeTime(run.created_utc)}${run.event ? ` on ${escapeHtml(run.event)}` : ""}${run.branch ? ` · <code>${escapeHtml(run.branch)}</code>` : ""}</span>` +
      (runLink ? `<a href="${escapeHtml(runLink)}" target="_blank" rel="noopener noreferrer">View run ↗</a>` : "")
    : "";
  return `<li>
    <span class="state wf ${dot}" aria-hidden="true"></span>
    <div>
      <a class="title" href="${escapeHtml(link)}" target="_blank" rel="noopener noreferrer">${escapeHtml(wf.name)}</a>
      <div class="meta">
        <span class="run ${escapeHtml(outcome)}">${escapeHtml(label)}</span>
        <code>${escapeHtml(wf.path || "")}</code>
        ${runInfo}
      </div>
    </div>
  </li>`;
}

function personItem(p, topCommits) {
  const avatar = /^https:\/\/avatars\.githubusercontent\.com\//.test(p.avatar_url || "")
    ? `<img src="${escapeHtml(p.avatar_url + (p.avatar_url.includes("?") ? "&" : "?") + "s=80")}" alt="" loading="lazy" width="40" height="40">`
    : '<span class="avatar" aria-hidden="true"></span>';
  const url = /^https:\/\/github\.com\//.test(p.url || "") ? p.url : "#";
  const width = Math.max(2, Math.round(((p.commits || 0) / (topCommits || 1)) * 100));
  return `<li><a href="${escapeHtml(url)}" target="_blank" rel="noopener noreferrer">
    ${avatar}
    <div>
      <strong>${escapeHtml(p.login)}${p.bot ? ' <span class="label">bot</span>' : ""}</strong>
      <span class="muted">${compact(p.commits)} commit${p.commits === 1 ? "" : "s"}</span>
      <div class="share" aria-hidden="true"><span style="width:${width}%"></span></div>
    </div>
  </a></li>`;
}

/* ---------- paged lists ---------- */

const LISTS = {
  issues: {
    list: "r-issues", count: "count-issues", pager: "pager-issues", noun: "issues",
    item: (i) => activityItem(i, false), empty: "No open issues 🎉",
  },
  pull_requests: {
    list: "r-pulls", count: "count-pulls", pager: "pager-pulls", noun: "pull requests",
    item: (i) => activityItem(i, true), empty: "No open pull requests.",
  },
  workflows: {
    list: "r-workflows", count: "count-actions", pager: "pager-actions", noun: "workflows",
    item: workflowItem, empty: "No GitHub Actions workflows in this repository.",
  },
  contributors: {
    list: "r-people", count: "count-people", pager: "pager-people", noun: "contributors",
    item: (p) => personItem(p, listState.topCommits), empty: "No contributors listed.",
  },
};

// Pages already loaded for the current repository, so going back is instant.
const listState = { repo: null, pages: {}, current: {}, totals: {}, loading: {}, topCommits: 1 };

function resetLists(repo, activity) {
  listState.repo = repo;
  listState.pages = {};
  listState.current = {};
  listState.totals = {};
  listState.loading = {};
  const firstPeople = activity.contributors?.items || [];
  listState.topCommits = Math.max(1, ...firstPeople.map((p) => p.commits || 0));

  const base = `https://github.com/${repo}`;
  $("new-issue").href = `${base}/issues/new`;
  $("all-issues").href = `${base}/issues`;
  $("new-pr").href = `${base}/compare`;
  $("all-pulls").href = `${base}/pulls`;
  $("all-actions").href = `${base}/actions`;
  $("all-people").href = `${base}/graphs/contributors`;

  for (const kind of Object.keys(LISTS)) {
    const data = normaliseListing(kind, activity[kind]);
    listState.pages[kind] = new Map([[1, data]]);
    listState.totals[kind] = data;
    renderList(kind, data);
  }
}

// Reports cached before pagination existed hold plain arrays.
function normaliseListing(kind, value) {
  if (Array.isArray(value)) {
    return { kind, items: value, page: 1, per_page: value.length || 10, total: value.length, total_pages: 1, has_next: false };
  }
  return value || { kind, items: [], page: 1, per_page: 10, total: 0, total_pages: 1, has_next: false };
}

function countLabel(data) {
  if (data.total !== null && data.total !== undefined) return compact(data.total);
  if (data.total_pages > 1) return `${compact((data.total_pages - 1) * data.per_page)}+`;
  if (data.has_next) return `${data.items.length}+`;
  return String(data.items.length);
}

function renderList(kind, data) {
  const cfg = LISTS[kind];
  listState.current[kind] = data.page;
  $(cfg.count).textContent = countLabel(listState.totals[kind]);

  const list = $(cfg.list);
  list.removeAttribute("aria-busy");
  list.classList.remove("is-loading");
  if (data.error && !data.items.length) {
    list.innerHTML = `<li class="empty">${escapeHtml(data.error)}</li>`;
  } else {
    list.innerHTML = data.items.length
      ? data.items.map(cfg.item).join("")
      : `<li class="empty">${escapeHtml(data.page > 1 ? "Nothing more on this page." : cfg.empty)}</li>`;
  }
  renderPager(kind, data);
}

/* Page numbers to show. Keeps a constant number of slots so buttons never jump:
   e.g. 1 2 3 4 5 … 12  ·  1 … 5 6 7 … 12  ·  1 … 8 9 10 11 12 */
function pageItems(current, total, siblings) {
  const slots = siblings * 2 + 5;
  if (total <= slots) return Array.from({ length: total }, (_, i) => i + 1);
  const range = (from, to) => Array.from({ length: to - from + 1 }, (_, i) => from + i);
  const leftDots = current - siblings > 3;
  const rightDots = current + siblings < total - 2;
  if (!leftDots) return [...range(1, 3 + siblings * 2), "…", total];
  if (!rightDots) return [1, "…", ...range(total - (2 + siblings * 2), total)];
  return [1, "…", ...range(current - siblings, current + siblings), "…", total];
}

const narrowScreen = window.matchMedia("(max-width: 560px)");

function pagerModel(kind, data) {
  const totals = listState.totals[kind];
  const known = data.total_pages || totals.total_pages || null;
  // Without a known last page, show what we can reach and hint that more exist.
  const last = known || (data.has_next ? data.page + 1 : data.page);
  const hasNext = data.page < last;
  return { current: data.page, last, known: Boolean(known), hasPrev: data.page > 1, hasNext };
}

function renderPager(kind, data, loadingPage = null) {
  const cfg = LISTS[kind];
  const pager = $(cfg.pager);
  const m = pagerModel(kind, data);
  if (!m.hasPrev && !m.hasNext) { pager.hidden = true; pager.innerHTML = ""; return; }

  const totals = listState.totals[kind];
  const start = (data.page - 1) * data.per_page + 1;
  const end = start + Math.max(data.items.length, 1) - 1;
  const hasTotal = totals.total !== null && totals.total !== undefined;
  const summary = data.items.length
    ? `Showing <strong>${start}–${end}</strong>${hasTotal ? ` of <strong>${compact(totals.total)}</strong>` : ""} ${escapeHtml(cfg.noun)}`
    : `Page ${data.page}`;

  const busy = loadingPage !== null;
  const items = pageItems(m.current, m.last, narrowScreen.matches ? 0 : 1);
  if (!m.known && m.hasNext) items.push("…");

  const numbers = items.map((n) => {
    if (n === "…") return '<li><span class="page-gap" aria-hidden="true">…</span></li>';
    const isCurrent = n === m.current;
    const isLoading = n === loadingPage;
    return `<li><button type="button" class="page-num${isCurrent ? " current" : ""}${isLoading ? " loading" : ""}"
      data-go="${n}" ${isCurrent ? 'aria-current="page"' : ""} ${busy ? "disabled" : ""}
      aria-label="${isCurrent ? `Page ${n}, current page` : `Go to page ${n}`}">${isLoading ? '<span class="spinner inline" aria-hidden="true"></span>' : n}</button></li>`;
  }).join("");

  pager.hidden = false;
  pager.innerHTML = `
    <p class="pager-summary" aria-live="polite">${busy ? `Loading page ${loadingPage}…` : summary}</p>
    <ul class="pager-pages">
      <li><button type="button" class="page-step" data-go="${m.current - 1}" ${m.hasPrev && !busy ? "" : "disabled"} aria-label="Previous page">
        <span aria-hidden="true">‹</span><span class="step-label">Prev</span></button></li>
      ${numbers}
      <li><button type="button" class="page-step" data-go="${m.current + 1}" ${m.hasNext && !busy ? "" : "disabled"} aria-label="Next page">
        <span class="step-label">Next</span><span aria-hidden="true">›</span></button></li>
    </ul>`;
}

// One request per page, shared by clicks and hover prefetches.
const inflight = new Map();

function fetchPage(kind, page) {
  const repo = listState.repo;
  const cached = listState.pages[kind]?.get(page);
  if (cached) return Promise.resolve(cached);
  const key = `${repo}|${kind}|${page}`;
  if (inflight.has(key)) return inflight.get(key);
  const params = new URLSearchParams({ repository: repo, kind, page: String(page) });
  const request = fetch(`/api/list?${params}`)
    .then(async (response) => {
      const data = await response.json().catch(() => ({}));
      if (!response.ok) throw new Error(typeof data.detail === "string" ? data.detail : `Could not load page ${page}.`);
      if (listState.repo === repo) listState.pages[kind].set(page, data);
      return data;
    })
    .finally(() => inflight.delete(key));
  inflight.set(key, request);
  return request;
}

function prefetch(kind, page) {
  const known = listState.pages[kind];
  if (!known || known.has(page) || page < 1) return;
  const m = pagerModel(kind, known.get(listState.current[kind]));
  if (page > m.last) return;
  fetchPage(kind, page).catch(() => { /* a click will retry and report it */ });
}

async function goToPage(kind, page, focusAfter = true) {
  const cfg = LISTS[kind];
  const repo = listState.repo;
  const currentData = listState.pages[kind]?.get(listState.current[kind]);
  if (!repo || !currentData || page < 1 || page === listState.current[kind] || listState.loading[kind]) return;
  const list = $(cfg.list);
  const pane = list.closest('[role="tabpanel"]');

  const show = (data) => {
    list.style.minHeight = "";
    renderList(kind, data);
    if (pane.getBoundingClientRect().top < 0) pane.scrollIntoView({ block: "start", behavior: "smooth" });
    if (focusAfter) $(cfg.pager).querySelector('[aria-current="page"]')?.focus({ preventScroll: true });
  };

  if (listState.pages[kind].has(page)) { show(listState.pages[kind].get(page)); return; }

  listState.loading[kind] = true;
  list.style.minHeight = `${list.offsetHeight}px`;  // keep the layout still while loading
  list.setAttribute("aria-busy", "true");
  list.classList.add("is-loading");
  renderPager(kind, currentData, page);

  try {
    const data = await fetchPage(kind, page);
    if (listState.repo !== repo) return;  // another repository was analysed meanwhile
    show(data);
  } catch (err) {
    list.style.minHeight = "";
    toast(err.message || `Could not load page ${page}.`);
    renderList(kind, currentData);
  } finally {
    listState.loading[kind] = false;
  }
}

for (const [kind, cfg] of Object.entries(LISTS)) {
  const pager = $(cfg.pager);
  pager.addEventListener("click", (e) => {
    const button = e.target.closest("button[data-go]");
    if (button && !button.disabled) goToPage(kind, Number(button.dataset.go));
  });
  const warm = (e) => {
    const button = e.target.closest("button[data-go]");
    if (button && !button.disabled) prefetch(kind, Number(button.dataset.go));
  };
  pager.addEventListener("pointerover", warm);
  pager.addEventListener("focusin", warm);
  pager.addEventListener("keydown", (e) => {
    const current = listState.current[kind];
    if (e.key === "ArrowLeft") { e.preventDefault(); goToPage(kind, current - 1); }
    if (e.key === "ArrowRight") {
      e.preventDefault();
      const m = pagerModel(kind, listState.pages[kind].get(current));
      if (m.hasNext) goToPage(kind, current + 1);
    }
  });
}

// Re-draw pagers when the screen crosses the phone breakpoint.
narrowScreen.addEventListener("change", () => {
  for (const kind of Object.keys(LISTS)) {
    const data = listState.pages[kind]?.get(listState.current[kind]);
    if (data && !listState.loading[kind]) renderPager(kind, data);
  }
});

/* ---------- tabs ---------- */

const tabs = [...document.querySelectorAll('[role="tab"]')];

function selectTab(id, focus = true) {
  for (const tab of tabs) {
    const selected = tab.id === id;
    tab.setAttribute("aria-selected", String(selected));
    tab.tabIndex = selected ? 0 : -1;
    $(tab.getAttribute("aria-controls")).hidden = !selected;
    if (selected && focus) tab.focus();
  }
}

tabs.forEach((tab, idx) => {
  tab.addEventListener("click", () => selectTab(tab.id));
  tab.addEventListener("keydown", (e) => {
    const move = { ArrowRight: 1, ArrowLeft: -1 }[e.key];
    if (move) selectTab(tabs[(idx + move + tabs.length) % tabs.length].id);
    if (e.key === "Home") selectTab(tabs[0].id);
    if (e.key === "End") selectTab(tabs[tabs.length - 1].id);
  });
});

/* ---------- actions ---------- */

const fileStem = () => lastReport.facts.repository.replace("/", "__");

$("share").addEventListener("click", () => copyText(location.href, "Share link copied"));
$("download").addEventListener("click", () =>
  downloadFile(`${fileStem()}.json`, JSON.stringify(lastReport, null, 2), "application/json"));
$("copy-review").addEventListener("click", () => copyText(lastReport.review, "Review copied"));
$("download-md").addEventListener("click", () =>
  downloadFile(`${fileStem()}-review.md`, `# ${lastReport.facts.repository}\n\n${lastReport.review}\n`, "text/markdown"));

/* ---------- GitHub sign-in ---------- */

const GITHUB_ICON = '<svg viewBox="0 0 16 16" aria-hidden="true"><path fill="currentColor" d="M8 0C3.58 0 0 3.58 0 8c0 3.54 2.29 6.53 5.47 7.59.4.07.55-.17.55-.38 0-.19-.01-.82-.01-1.49-2.01.37-2.53-.49-2.69-.94-.09-.23-.48-.94-.82-1.13-.28-.15-.68-.52-.01-.53.63-.01 1.08.58 1.23.82.72 1.21 1.87.87 2.33.66.07-.52.28-.87.51-1.07-1.78-.2-3.64-.89-3.64-3.95 0-.87.31-1.59.82-2.15-.08-.2-.36-1.02.08-2.12 0 0 .67-.21 2.2.82.64-.18 1.32-.27 2-.27.68 0 1.36.09 2 .27 1.53-1.04 2.2-.82 2.2-.82.44 1.1.16 1.92.08 2.12.51.56.82 1.27.82 2.15 0 3.07-1.87 3.75-3.65 3.95.29.25.54.73.54 1.48 0 1.07-.01 1.93-.01 2.2 0 .21.15.46.55.38A8.013 8.013 0 0016 8c0-4.42-3.58-8-8-8z"/></svg>';
const PENDING_FIX_KEY = "repo-analyser.pending-fix";
let serverConfig = {};
let account = { signed_in: false, user: null, sign_in_available: false };

function signInUrl() {
  const url = new URL(location.href);
  if (lastReport) url.searchParams.set("repo", lastReport.facts.repository);
  if (fixState.proposal) url.searchParams.set("tab", "fix");
  url.searchParams.delete("signin");
  return `/auth/login?next=${encodeURIComponent(url.pathname + url.search)}`;
}

function rememberPendingFix() {
  if (!fixState.proposal) return;
  try {
    sessionStorage.setItem(PENDING_FIX_KEY, JSON.stringify({
      id: fixState.proposal.id,
      repo: fixState.proposal.repository,
      selected: [...fixState.selected],
      title: $("pr-title").value,
    }));
  } catch { /* private mode: they'll just regenerate */ }
}

const ICONS = {
  chevron: '<svg class="chev" viewBox="0 0 12 12" aria-hidden="true"><path d="M3 4.5 6 7.5l3-3" fill="none" stroke="currentColor" stroke-width="1.6" stroke-linecap="round" stroke-linejoin="round"/></svg>',
  user: '<svg viewBox="0 0 16 16" aria-hidden="true"><circle cx="8" cy="5.5" r="2.8" fill="none" stroke="currentColor" stroke-width="1.5"/><path d="M2.8 14c.6-2.6 2.7-4 5.2-4s4.6 1.4 5.2 4" fill="none" stroke="currentColor" stroke-width="1.5" stroke-linecap="round"/></svg>',
  pulls: '<svg viewBox="0 0 16 16" aria-hidden="true"><circle cx="4" cy="3.5" r="1.8" fill="none" stroke="currentColor" stroke-width="1.4"/><circle cx="4" cy="12.5" r="1.8" fill="none" stroke="currentColor" stroke-width="1.4"/><circle cx="12" cy="12.5" r="1.8" fill="none" stroke="currentColor" stroke-width="1.4"/><path d="M4 5.3v5.4M12 10.7V6.5a2 2 0 0 0-2-2H7.5m1.5-2-2 2 2 2" fill="none" stroke="currentColor" stroke-width="1.4" stroke-linecap="round" stroke-linejoin="round"/></svg>',
  signOut: '<svg viewBox="0 0 16 16" aria-hidden="true"><path d="M6 2.5H3.5a1 1 0 0 0-1 1v9a1 1 0 0 0 1 1H6M10.5 11 13.5 8l-3-3M13.5 8H6" fill="none" stroke="currentColor" stroke-width="1.5" stroke-linecap="round" stroke-linejoin="round"/></svg>',
  external: '<svg class="ext" viewBox="0 0 12 12" aria-hidden="true"><path d="M4.5 2.5h5v5M9.5 2.5 3 9" fill="none" stroke="currentColor" stroke-width="1.4" stroke-linecap="round" stroke-linejoin="round"/></svg>',
};

function avatarHtml(user, large = false) {
  const cls = large ? "avatar lg" : "avatar";
  if (/^https:\/\/avatars\.githubusercontent\.com\//.test(user.avatar_url || "")) {
    const src = new URL(user.avatar_url);
    src.searchParams.set("s", large ? "80" : "52");
    return `<img class="${cls}" src="${escapeHtml(src.href)}" alt="">`;
  }
  return `<span class="${cls}" aria-hidden="true">${escapeHtml((user.login || "?")[0].toUpperCase())}</span>`;
}

let closeProfileMenu = () => {};

function renderAccount() {
  const box = $("account");
  closeProfileMenu();
  if (account.signed_in && account.user) {
    const u = account.user;
    const profile = `https://github.com/${encodeURIComponent(u.login)}`;
    const pulls = `https://github.com/pulls?q=${encodeURIComponent(`is:pr author:${u.login} head:repo-analyser`)}`;
    box.innerHTML = `
      <button type="button" class="profile-btn" id="profile-btn" aria-haspopup="menu" aria-expanded="false"
              aria-controls="profile-menu" title="Signed in as ${escapeHtml(u.login)}">
        ${avatarHtml(u)}<span class="who">${escapeHtml(u.login)}</span>${ICONS.chevron}
      </button>
      <div class="menu" id="profile-menu" role="menu" aria-label="Account" hidden>
        <div class="menu-head">
          ${avatarHtml(u, true)}
          <div class="names">
            <strong>${escapeHtml(u.name || u.login)}</strong>
            <span>@${escapeHtml(u.login)}</span>
          </div>
        </div>
        <hr>
        <a class="menu-item" role="menuitem" href="${profile}" target="_blank" rel="noopener noreferrer">${ICONS.user}Your GitHub profile${ICONS.external}</a>
        <a class="menu-item" role="menuitem" href="${pulls}" target="_blank" rel="noopener noreferrer">${ICONS.pulls}Your fix pull requests${ICONS.external}</a>
        <hr>
        <button type="button" class="menu-item danger" role="menuitem" id="sign-out">${ICONS.signOut}Sign out</button>
      </div>`;
    setupProfileMenu();
  } else if (account.sign_in_available) {
    box.innerHTML = `<a id="sign-in" class="ghost signin-btn" href="/auth/login">${GITHUB_ICON} Sign in</a>`;
    $("sign-in").addEventListener("click", (e) => {
      e.preventDefault();
      rememberPendingFix();
      location.href = signInUrl();
    });
  } else {
    box.innerHTML = "";
  }
}

function setupProfileMenu() {
  const button = $("profile-btn");
  const menu = $("profile-menu");
  const items = () => [...menu.querySelectorAll(".menu-item:not([disabled])")];

  const onOutside = (e) => { if (!menu.contains(e.target) && !button.contains(e.target)) close(); };
  const onKey = (e) => {
    if (e.key === "Escape") { close(); button.focus(); return; }
    if (!menu.contains(document.activeElement) && e.key !== "ArrowDown" && e.key !== "ArrowUp") return;
    const list = items();
    const i = list.indexOf(document.activeElement);
    if (e.key === "ArrowDown") { e.preventDefault(); list[(i + 1) % list.length].focus(); }
    else if (e.key === "ArrowUp") { e.preventDefault(); list[(i - 1 + list.length) % list.length].focus(); }
    else if (e.key === "Home") { e.preventDefault(); list[0].focus(); }
    else if (e.key === "End") { e.preventDefault(); list[list.length - 1].focus(); }
    else if (e.key === "Tab" && menu.contains(document.activeElement)) close();
  };
  function open(focusFirst) {
    menu.hidden = false;
    button.setAttribute("aria-expanded", "true");
    document.addEventListener("pointerdown", onOutside);
    document.addEventListener("keydown", onKey);
    if (focusFirst) items()[0].focus();
  }
  function close() {
    if (menu.hidden) return;
    menu.hidden = true;
    button.setAttribute("aria-expanded", "false");
    document.removeEventListener("pointerdown", onOutside);
    document.removeEventListener("keydown", onKey);
  }
  closeProfileMenu = close;

  button.addEventListener("click", (e) => (menu.hidden ? open(e.detail === 0) : close()));
  button.addEventListener("keydown", (e) => {
    if ((e.key === "ArrowDown" || e.key === "ArrowUp") && menu.hidden) { e.preventDefault(); e.stopPropagation(); open(true); }
  });
  menu.querySelectorAll("a.menu-item").forEach((a) => a.addEventListener("click", close));

  $("sign-out").addEventListener("click", async (e) => {
    const item = e.currentTarget;
    item.disabled = true;
    item.lastChild.textContent = "Signing out…";
    await fetch("/auth/logout", { method: "POST", headers: { "X-Requested-With": "repo-analyser" } }).catch(() => {});
    account = { ...account, signed_in: false, user: null };
    renderAccount();
    renderPrBox();
    toast("Signed out of GitHub on Repo Analyser");
    $("sign-in")?.focus();
  });
}

async function loadAccount() {
  try {
    account = await fetch("/api/me").then((r) => r.json());
  } catch { /* stay signed out */ }
  renderAccount();
}

function fallbackBadge(isFallback) {
  return isFallback
    ? ` <span class="fallback-badge" title="The main model had reached its free limit, so a backup model answered.">backup model</span>`
    : "";
}

/* ---------- AI quota wait ---------- */

const AI_WAIT_KEY = "repo-analyser:ai-ready-at";

function rememberAiWait(wait) {
  if (!wait || !wait.seconds) return null;
  const readyAt = Date.now() + wait.seconds * 1000;
  try { localStorage.setItem(AI_WAIT_KEY, JSON.stringify({ readyAt, scope: wait.scope, total: wait.seconds })); } catch { /* private mode */ }
  return { readyAt, scope: wait.scope, total: wait.seconds };
}

function storedAiWait() {
  try {
    const wait = JSON.parse(localStorage.getItem(AI_WAIT_KEY) || "null");
    if (wait && wait.readyAt > Date.now()) return wait;
    localStorage.removeItem(AI_WAIT_KEY);
  } catch { /* ignore */ }
  return null;
}

function formatWait(ms) {
  const total = Math.max(0, Math.ceil(ms / 1000));
  const h = Math.floor(total / 3600), m = Math.floor((total % 3600) / 60), sec = total % 60;
  const pad = (n) => String(n).padStart(2, "0");
  return h ? `${h}:${pad(m)}:${pad(sec)}` : `${m}:${pad(sec)}`;
}

function spokenWait(ms) {
  const minutes = Math.ceil(ms / 60000);
  if (minutes <= 1) return "less than a minute";
  if (minutes < 60) return `${minutes} minutes`;
  const h = Math.floor(minutes / 60), m = minutes % 60;
  return `${h} hour${h > 1 ? "s" : ""}${m ? ` ${m} minutes` : ""}`;
}

const waitTimers = new Map();

/* Draws a countdown card in `box`; `onRetry` runs when the person clicks Try again. */
function showAiWait(box, wait, { what, onRetry }) {
  clearInterval(waitTimers.get(box));
  const daily = wait.scope === "day";
  const clock = new Date(wait.readyAt).toLocaleTimeString([], { hour: "numeric", minute: "2-digit" });
  box.innerHTML = `
    <div class="wait-card" role="status">
      <div class="wait-icon" aria-hidden="true">
        <svg viewBox="0 0 24 24"><path d="M7 3h10M7 21h10M8 3c0 4 4 5.5 4 9s-4 5-4 9M16 3c0 4-4 5.5-4 9s4 5 4 9" fill="none" stroke="currentColor" stroke-width="1.7" stroke-linecap="round"/></svg>
      </div>
      <div class="wait-body">
        <h4>${daily ? "The AI has reached today's free limit" : "The AI needs a short breather"}</h4>
        <p class="muted">${escapeHtml(what)} will be ready again soon. Everything else on this page still works.</p>
        <div class="wait-clock">
          <span class="wait-time" aria-hidden="true">${formatWait(wait.readyAt - Date.now())}</span>
          <span class="wait-at">left · ready around ${escapeHtml(clock)}</span>
        </div>
        <div class="wait-bar" aria-hidden="true"><span></span></div>
        <span class="sr-only wait-spoken"></span>
        <div class="wait-actions">
          <button type="button" class="primary wait-retry" disabled>Try again</button>
          <span class="muted small wait-note">${daily
            ? "Groq's free plan allows a set amount of AI use per day."
            : "Groq's free plan allows a set amount of AI use per minute."}</span>
        </div>
      </div>
    </div>`;
  const time = box.querySelector(".wait-time");
  const bar = box.querySelector(".wait-bar span");
  const spoken = box.querySelector(".wait-spoken");
  const button = box.querySelector(".wait-retry");
  const totalMs = Math.max(1000, (wait.total || 60) * 1000);
  let lastSpoken = "";

  function tick() {
    const left = wait.readyAt - Date.now();
    if (left <= 0) {
      clearInterval(waitTimers.get(box));
      waitTimers.delete(box);
      box.querySelector(".wait-card").classList.add("ready");
      box.querySelector("h4").textContent = "The AI is ready again";
      box.querySelector(".wait-body > p").textContent = `${what} can run again now.`;
      time.textContent = "0:00";
      box.querySelector(".wait-at").textContent = "ready now";
      bar.style.width = "100%";
      spoken.textContent = `${what} is ready again.`;
      button.disabled = false;
      button.textContent = "Try again now";
      if (box.closest("[hidden]") === null) button.focus({ preventScroll: true });
      toast(`${what} is ready again`);
      return;
    }
    time.textContent = formatWait(left);
    bar.style.width = `${Math.min(100, 100 - (left / totalMs) * 100)}%`;
    const words = `Ready in about ${spokenWait(left)}.`;
    if (words !== lastSpoken) { spoken.textContent = words; lastSpoken = words; }
    button.textContent = `Try again in ${formatWait(left)}`;
  }
  tick();
  if (wait.readyAt > Date.now()) waitTimers.set(box, setInterval(tick, 1000));
  button.addEventListener("click", () => {
    clearInterval(waitTimers.get(box));
    waitTimers.delete(box);
    onRetry();
  });
}

function stopAiWait(box) {
  clearInterval(waitTimers.get(box));
  waitTimers.delete(box);
}

/* ---------- Fix with AI ---------- */

const fixState = { repo: null, proposal: null, selected: new Set(), busy: false, timers: [] };

function fixSection(name) {
  for (const id of ["fix-intro", "fix-loading", "fix-error", "fix-wait", "fix-results"]) $(id).hidden = id !== name;
  if (name !== "fix-wait") stopAiWait($("fix-wait"));
}

function resetFix(repo) {
  fixState.repo = repo;
  fixState.proposal = null;
  fixState.selected = new Set();
  $("count-fix").textContent = "";
  $("pr-result").hidden = true;
  $("pr-steps").hidden = true;
  fixSection("fix-intro");
  const unavailable = $("fix-unavailable");
  if (serverConfig.fixes_available === false) {
    $("fix-start").disabled = true;
    unavailable.hidden = false;
    unavailable.textContent = "AI fixes are off on this server: it needs GROQ_API_KEY.";
  } else {
    $("fix-start").disabled = false;
    unavailable.hidden = true;
  }
}

function runSteps(listId, steps, elapsedId) {
  clearFixTimers();
  const list = $(listId);
  list.hidden = false;
  list.innerHTML = steps.map(([label]) => `<li>${escapeHtml(label)}</li>`).join("");
  const items = [...list.children];
  steps.forEach(([, at], idx) => {
    fixState.timers.push(setTimeout(() => items.forEach((li, j) => {
      li.classList.toggle("done", j < idx);
      li.classList.toggle("active", j === idx);
    }), at));
  });
  if (elapsedId) {
    const began = Date.now();
    $(elapsedId).textContent = "0";
    fixState.timers.push(setInterval(() => { $(elapsedId).textContent = Math.round((Date.now() - began) / 1000); }, 500));
  }
}

function clearFixTimers() {
  fixState.timers.forEach((t) => { clearTimeout(t); clearInterval(t); });
  fixState.timers = [];
}

async function startFixes() {
  if (!lastReport || fixState.busy) return;
  const repo = lastReport.facts.repository;
  const waiting = storedAiWait();
  if (waiting) {
    showFixWait(waiting);
    return;
  }
  fixState.busy = true;
  fixSection("fix-loading");
  runSteps("fix-steps", [
    ["Reading the main source files", 0],
    ["Reviewing the code with AI", 2500],
    ["Checking each suggested fix applies cleanly", 25000],
  ], "fix-elapsed");
  try {
    const response = await fetch("/api/fixes", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ repository: repo }),
    });
    const data = await response.json().catch(() => ({}));
    if (fixState.repo !== repo) return;
    if (response.status === 429 && data.detail && data.detail.wait) {
      showFixWait(rememberAiWait(data.detail.wait));
      return;
    }
    if (!response.ok) throw new Error(typeof data.detail === "string" ? data.detail : "Could not review the code.");
    showFixes(data);
  } catch (err) {
    if (fixState.repo !== repo) return;
    $("fix-error-text").textContent = err.message || "Could not review the code.";
    fixSection("fix-error");
  } finally {
    clearFixTimers();
    fixState.busy = false;
  }
}

function showFixWait(wait) {
  const box = $("fix-wait");
  fixSection("fix-wait");
  showAiWait(box, wait, { what: "Fix with AI", onRetry: startFixes });
}

function diffHtml(diff) {
  return diff.split("\n").map((line) => {
    const cls = line.startsWith("+++") || line.startsWith("---") ? "meta"
      : line.startsWith("@@") ? "hunk" : line.startsWith("+") ? "add" : line.startsWith("-") ? "del" : "";
    return `<span class="${cls}">${escapeHtml(line) || " "}</span>`;
  }).join("");
}

function fileLink(proposal, f) {
  const path = f.file.split("/").map(encodeURIComponent).join("/");
  return `https://github.com/${proposal.repository}/blob/${proposal.base_sha}/${path}${f.line ? `#L${f.line}` : ""}`;
}

function showFixes(proposal, selected = null, title = "") {
  fixState.proposal = proposal;
  const ready = proposal.findings.filter((f) => f.status === "ready");
  fixState.selected = new Set(selected ? selected.filter((id) => ready.some((f) => f.id === id)) : ready.map((f) => f.id));

  $("fix-summary").textContent = proposal.summary || (proposal.findings.length ? "" : "No problems found.");
  const bySev = (s) => proposal.findings.filter((f) => f.severity === s).length;
  $("fix-stats").innerHTML = [
    ["high", bySev("high")], ["medium", bySev("medium")], ["low", bySev("low")],
  ].filter(([, n]) => n).map(([s, n]) => `<span class="sev ${s}">${n} ${s}</span>`).join("")
    + (ready.length ? `<span class="badge good">${ready.length} with a fix</span>` : "");
  $("fix-files").innerHTML = `Reviewed ${proposal.files_reviewed.length} file${proposal.files_reviewed.length === 1 ? "" : "s"}: ${escapeHtml(proposal.files_reviewed.join(", "))} · ${escapeHtml(proposal.model)}${fallbackBadge(proposal.ai_fallback)}`;
  $("count-fix").textContent = proposal.findings.length ? String(proposal.findings.length) : "0";

  $("fix-list").innerHTML = proposal.findings.length ? proposal.findings.map((f) => {
    const fixable = f.status === "ready";
    const where = `${escapeHtml(f.file)}${f.line ? `:${f.line}` : ""}`;
    return `<li class="finding${fixable ? "" : " no-fix"}">
      <label class="finding-head">
        <input type="checkbox" data-id="${escapeHtml(f.id)}" ${fixable ? "" : "disabled"} ${fixState.selected.has(f.id) ? "checked" : ""}
          aria-label="Include fix: ${escapeHtml(f.title)}">
        <span class="finding-title">
          <span class="sev ${escapeHtml(f.severity)}">${escapeHtml(f.severity)}</span>
          <span class="cat">${escapeHtml(f.category)}</span>
          <strong>${escapeHtml(f.title)}</strong>
        </span>
      </label>
      <div class="finding-body">
        <p class="where"><a href="${escapeHtml(fileLink(proposal, f))}" target="_blank" rel="noopener noreferrer"><code>${where}</code> ↗</a></p>
        ${f.detail ? `<p>${escapeHtml(f.detail)}</p>` : ""}
        ${fixable
          ? `<details><summary>View change</summary><pre class="diff">${diffHtml(f.diff)}</pre></details>`
          : `<p class="no-fix-note">No automatic fix: ${escapeHtml(f.reason || "fix this one by hand.")}</p>`}
      </div>
    </li>`;
  }).join("") : '<li class="empty">No bugs, security issues or quality problems were found in the reviewed files. 🎉</li>';

  $("pr-box").hidden = ready.length === 0;
  $("pr-title").value = title || "";
  $("pr-title").placeholder = defaultPrTitle();
  $("pr-result").hidden = true;
  $("pr-steps").hidden = true;
  updateSelection();
  renderPrBox();
  fixSection("fix-results");
}

function defaultPrTitle() {
  const chosen = (fixState.proposal?.findings || []).filter((f) => fixState.selected.has(f.id));
  const n = (c) => chosen.filter((f) => f.category === c).length;
  const parts = [[n("security"), "security fix"], [n("bug"), "bug fix"], [n("quality"), "quality improvement"]]
    .filter(([k]) => k).map(([k, w]) => `${k} ${w}${k === 1 ? "" : "s"}`);
  return parts.length ? `Fix ${parts.join(", ")}` : "Code fixes";
}

function updateSelection() {
  const chosen = (fixState.proposal?.findings || []).filter((f) => fixState.selected.has(f.id));
  const files = new Set(chosen.map((f) => f.file));
  $("fix-selected").textContent = chosen.length
    ? `${chosen.length} fix${chosen.length === 1 ? "" : "es"} selected in ${files.size} file${files.size === 1 ? "" : "s"}`
    : "No fixes selected";
  $("pr-title").placeholder = defaultPrTitle();
  renderPrBox();
}

function renderPrBox() {
  if (!fixState.proposal) return;
  const signIn = $("pr-signin");
  const open = $("pr-open");
  const hint = $("pr-hint");
  const count = fixState.selected.size;
  if (!account.sign_in_available) {
    signIn.hidden = true; open.hidden = true;
    hint.textContent = "GitHub sign-in isn't set up on this server, so pull requests can't be opened from here.";
    return;
  }
  if (!account.signed_in) {
    signIn.hidden = false; open.hidden = true;
    signIn.innerHTML = `${GITHUB_ICON} Sign in with GitHub to continue`;
    signIn.href = "#";
    hint.textContent = "Your selection is kept while you sign in.";
    return;
  }
  signIn.hidden = true; open.hidden = false;
  open.disabled = count === 0 || fixState.busy;
  open.innerHTML = `${GITHUB_ICON} Open pull request${count ? ` with ${count} fix${count === 1 ? "" : "es"}` : ""}`;
  hint.textContent = count ? `As ${account.user.login}` : "Select at least one fix.";
}

async function openPullRequest() {
  const proposal = fixState.proposal;
  if (!proposal || fixState.busy || fixState.selected.size === 0) return;
  fixState.busy = true;
  renderPrBox();
  $("pr-result").hidden = true;
  runSteps("pr-steps", [
    ["Checking your access to the repository", 0],
    ["Forking it to your account if needed", 1500],
    ["Committing the fixes to a new branch", 6000],
    ["Opening the pull request", 9000],
  ]);
  try {
    const response = await fetch(`/api/fixes/${encodeURIComponent(proposal.id)}/pull-request`, {
      method: "POST",
      headers: { "Content-Type": "application/json", "X-Requested-With": "repo-analyser" },
      body: JSON.stringify({ finding_ids: [...fixState.selected], title: $("pr-title").value.trim() || null }),
    });
    const data = await response.json().catch(() => ({}));
    if (response.status === 401) {
      account = { ...account, signed_in: false, user: null };
      renderAccount();
      throw new Error("Your GitHub sign-in expired. Sign in again; your selection is kept.");
    }
    if (!response.ok) throw new Error(typeof data.detail === "string" ? data.detail : "Could not open the pull request.");
    try { sessionStorage.removeItem(PENDING_FIX_KEY); } catch { /* ignore */ }
    const safeUrl = /^https:\/\/github\.com\//.test(data.url || "") ? data.url : "#";
    const skipped = (data.skipped || []).map((s) => `<li>${escapeHtml(s.id)}: ${escapeHtml(s.reason)}</li>`).join("");
    $("pr-result").innerHTML = `<div class="pr-success">
      <span class="tick" aria-hidden="true">✓</span>
      <div>
        <h4>Pull request #${escapeHtml(data.number)} opened</h4>
        <p>${escapeHtml(data.title)}</p>
        <p class="muted small">Branch <code>${escapeHtml(data.branch)}</code>${data.forked ? ` on your fork <code>${escapeHtml(data.head_repository)}</code>` : ""} · ${data.files_changed.length} file${data.files_changed.length === 1 ? "" : "s"} changed</p>
        ${skipped ? `<p class="small">Left out:</p><ul class="small">${skipped}</ul>` : ""}
        <p><a class="primary small-btn" href="${escapeHtml(safeUrl)}" target="_blank" rel="noopener noreferrer">View pull request ↗</a></p>
      </div>
    </div>`;
    $("pr-result").hidden = false;
    $("pr-steps").hidden = true;
    toast("Pull request opened");
  } catch (err) {
    $("pr-steps").hidden = true;
    $("pr-result").innerHTML = `<p class="fix-error">${escapeHtml(err.message)}</p>`;
    $("pr-result").hidden = false;
  } finally {
    clearFixTimers();
    fixState.busy = false;
    renderPrBox();
  }
}

async function restorePendingFix(repo) {
  let pending = null;
  try { pending = JSON.parse(sessionStorage.getItem(PENDING_FIX_KEY) || "null"); } catch { /* ignore */ }
  const wantsFixTab = new URLSearchParams(location.search).get("tab") === "fix";
  if (pending && pending.repo?.toLowerCase() === repo.toLowerCase()) {
    try {
      const response = await fetch(`/api/fixes/${encodeURIComponent(pending.id)}`);
      if (response.ok && fixState.repo === repo) {
        showFixes(await response.json(), pending.selected, pending.title);
        selectTab("tab-fix", false);
        $("pr-box").scrollIntoView({ block: "center" });
        return;
      }
      toast("Those fixes expired. Run the review again.");
    } catch { /* fall through */ }
    try { sessionStorage.removeItem(PENDING_FIX_KEY); } catch { /* ignore */ }
  }
  if (wantsFixTab) selectTab("tab-fix", false);
}

$("fix-start").addEventListener("click", startFixes);
$("fix-retry").addEventListener("click", startFixes);
$("fix-restart").addEventListener("click", startFixes);
$("fix-list").addEventListener("change", (e) => {
  const box = e.target.closest('input[type="checkbox"][data-id]');
  if (!box) return;
  if (box.checked) fixState.selected.add(box.dataset.id); else fixState.selected.delete(box.dataset.id);
  updateSelection();
});
$("fix-select-all").addEventListener("click", () => {
  fixState.proposal?.findings.filter((f) => f.status === "ready").forEach((f) => fixState.selected.add(f.id));
  $("fix-list").querySelectorAll("input[data-id]:not(:disabled)").forEach((b) => { b.checked = true; });
  updateSelection();
});
$("fix-select-none").addEventListener("click", () => {
  fixState.selected.clear();
  $("fix-list").querySelectorAll("input[data-id]").forEach((b) => { b.checked = false; });
  updateSelection();
});
$("pr-signin").addEventListener("click", (e) => {
  e.preventDefault();
  rememberPendingFix();
  location.href = signInUrl();
});
$("pr-open").addEventListener("click", openPullRequest);

/* ---------- boot ---------- */

async function loadConfig() {
  try {
    const cfg = await fetch("/api/config").then((r) => r.json());
    serverConfig = cfg;
    $("cache-min").textContent = cfg.cache_minutes;
    if (!cfg.ai_available) {
      els.useAi.checked = false;
      els.useAi.disabled = true;
      $("ai-note").textContent = "(off: add GROQ_API_KEY to the server)";
    }
  } catch { /* the analyse call will report connection problems */ }
}

renderChips();
Promise.all([loadConfig(), loadAccount()]).then(() => {
  const params = new URLSearchParams(location.search);
  if (params.get("signin") === "failed") toast("GitHub sign-in didn't complete. Try again.");
  const preset = params.get("repo");
  if (preset) { els.repo.value = preset; start(); }
});
