import { memo, useCallback, useEffect, useMemo, useRef, useState } from "react";
import { useApp } from "../context/AppContext.jsx";
import { useToast } from "../context/ToastContext.jsx";
import { useElapsed, useSteps } from "../hooks/timers.js";
import { api } from "../lib/api.js";
import { plural, safeGitHub } from "../lib/format.js";
import { downloadFile, fileLink } from "../lib/files.js";
import { PENDING_FIX_KEY, readJson, remove } from "../lib/storage.js";
import { ExternalLink, FallbackBadge, Severity, Steps } from "./common.jsx";
import { GitHubIcon } from "./Icons.jsx";
import WaitCard from "./WaitCard.jsx";

const FIX_STEPS = [
  ["Reading the main source files", 0],
  ["Reviewing the code with AI", 2500],
  ["Checking each suggested fix applies cleanly", 25000],
];
const PR_STEPS = [
  ["Checking your access to the repository", 0],
  ["Forking it to your account if needed", 1500],
  ["Committing the fixes to a new branch", 6000],
  ["Opening the pull request", 9000],
];
const labels = (steps) => steps.map(([label]) => label);

/** Find issues with AI, review each fix, then open a pull request from the user's account. */
export default function FixPane({ repo, model, onCount, onShowTab }) {
  const { config, account, signIn, sessionExpired, registerPendingFix } = useApp();
  const toast = useToast();
  const [phase, setPhase] = useState("intro");   // intro | loading | error | wait | results
  const [error, setError] = useState("");
  const [wait, setWait] = useState(null);
  const [proposal, setProposal] = useState(null);
  const [selected, setSelected] = useState(() => new Set());
  const [prTitle, setPrTitle] = useState("");
  const [pr, setPr] = useState({ state: "idle" });   // idle | running | done | error
  const prBox = useRef(null);
  const elapsed = useElapsed(phase === "loading");
  const fixStep = useSteps(FIX_STEPS, phase === "loading");
  const prStep = useSteps(PR_STEPS, pr.state === "running");

  const showFixes = useCallback((data, keep = null, title = "") => {
    const ready = data.findings.filter((f) => f.status === "ready");
    // Fixes the double-check doubted start unticked: the person opts in after reading the note.
    setSelected(new Set(keep
      ? keep.filter((id) => ready.some((f) => f.id === id))
      : ready.filter((f) => f.check !== "doubtful").map((f) => f.id)));
    setProposal(data);
    setPrTitle(title);
    setPr({ state: "idle" });
    setPhase("results");
    onCount(String(data.findings.length));
  }, [onCount]);

  // Keep the selection across the GitHub sign-in round trip.
  const latest = useRef(null);
  useEffect(() => { latest.current = { proposal, selected, prTitle }; });
  useEffect(() => {
    registerPendingFix(() => {
      const { proposal: p, selected: s, prTitle: t } = latest.current || {};
      return p ? { id: p.id, repo: p.repository, selected: [...s], title: t } : null;
    });
    return () => registerPendingFix(null);
  }, [registerPendingFix]);

  // Back from sign-in: bring the fixes and selection back.
  useEffect(() => {
    const pending = readJson(sessionStorage, PENDING_FIX_KEY, null);
    if (!pending || pending.repo?.toLowerCase() !== repo.toLowerCase()) return undefined;
    let cancelled = false;
    api(`/api/fixes/${encodeURIComponent(pending.id)}`)
      .then((data) => {
        if (cancelled) return;
        showFixes(data, pending.selected, pending.title);
        onShowTab("fix");
        requestAnimationFrame(() => prBox.current?.scrollIntoView({ block: "center" }));
      })
      .catch(() => {
        if (cancelled) return;
        toast("Those fixes expired. Run the review again.");
        remove(sessionStorage, PENDING_FIX_KEY);
      });
    return () => { cancelled = true; };
  }, [repo]);  // eslint-disable-line react-hooks/exhaustive-deps

  const start = async () => {
    if (phase === "loading") return;
    setPhase("loading");
    try {
      showFixes(await api("/api/fixes", { method: "POST", body: { repository: repo, model } }));
    } catch (err) {
      const retryWait = err.status === 429 && err.data?.detail?.wait;
      if (retryWait?.seconds) { setWait(retryWait); setPhase("wait"); return; }
      setError(err.status === 0 ? "Couldn't reach the server. Try again." : err.message || "Could not review the code.");
      setPhase("error");
    }
  };

  const toggle = useCallback((id, on) => setSelected((s) => {
    const next = new Set(s);
    if (on) next.add(id); else next.delete(id);
    return next;
  }), []);

  const findings = useMemo(() => proposal?.findings || [], [proposal]);
  const ready = useMemo(() => findings.filter((f) => f.status === "ready"), [findings]);
  const chosen = useMemo(() => findings.filter((f) => selected.has(f.id)), [findings, selected]);
  const defaultTitle = useMemo(() => {
    const n = (c) => chosen.filter((f) => f.category === c).length;
    const parts = [[n("security"), "security fix"], [n("bug"), "bug fix"], [n("quality"), "quality improvement"]]
      .filter(([k]) => k).map(([k, w]) => `${k} ${w}${k === 1 ? "" : "s"}`);
    return parts.length ? `Fix ${parts.join(", ")}` : "Code fixes";
  }, [chosen]);

  const [patchBusy, setPatchBusy] = useState(false);
  const downloadPatch = async () => {
    if (!proposal || selected.size === 0 || patchBusy) return;
    setPatchBusy(true);
    try {
      const response = await fetch(`/api/fixes/${encodeURIComponent(proposal.id)}/patch`, {
        method: "POST", headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ finding_ids: [...selected] }),
      });
      if (!response.ok) {
        const data = await response.json().catch(() => ({}));
        throw new Error(typeof data.detail === "string" ? data.detail : "Couldn't build the patch.");
      }
      downloadFile(`${proposal.repository.replace("/", "__")}-fixes.patch`, await response.text(), "text/x-diff");
      toast("Patch downloaded");
    } catch (err) {
      toast(err.message || "Couldn't build the patch.");
    } finally {
      setPatchBusy(false);
    }
  };

  const openPullRequest = async () => {
    if (!proposal || pr.state === "running" || selected.size === 0) return;
    setPr({ state: "running" });
    try {
      const data = await api(`/api/fixes/${encodeURIComponent(proposal.id)}/pull-request`, {
        method: "POST", sameSite: true, body: { finding_ids: [...selected], title: prTitle.trim() || null },
      });
      remove(sessionStorage, PENDING_FIX_KEY);
      setPr({ state: "done", data });
      toast("Pull request opened");
    } catch (err) {
      if (err.status === 401) {
        sessionExpired();
        setPr({ state: "error", message: "Your GitHub sign-in expired. Sign in again; your selection is kept." });
      } else {
        setPr({ state: "error", message: err.message || "Could not open the pull request." });
      }
    }
  };

  if (phase === "intro") {
    const off = config.loaded && config.fixes_available === false;
    return (
      <section className="fix-intro">
        <h3>Find and fix issues with AI</h3>
        <p className="muted">The AI reviews the main source files for bugs, security vulnerabilities and
          code quality problems, and suggests small fixes. You choose which fixes to keep, then Repo Analyser
          opens a pull request from your GitHub account for the maintainers to review and merge.</p>
        <ol className="flow">
          <li><span>1</span>Analyse the code</li>
          <li><span>2</span>Review each change</li>
          <li><span>3</span>Open a pull request</li>
        </ol>
        <button type="button" className="primary" disabled={off} onClick={start}>Find issues and suggest fixes</button>
        {off && <p className="notice">AI fixes are off on this server: it needs GROQ_API_KEY.</p>}
      </section>
    );
  }
  if (phase === "loading") {
    return (
      <section aria-live="polite" aria-busy="true">
        <div className="loading-head">
          <div>
            <h3>Reviewing the code</h3>
            <p className="muted small">{elapsed}s elapsed · usually under a minute</p>
          </div>
        </div>
        <Steps labels={labels(FIX_STEPS)} active={fixStep} />
      </section>
    );
  }
  if (phase === "error") {
    return (
      <section className="fix-error" role="alert">
        <p>{error}</p>
        <button type="button" className="ghost" onClick={start}>Try again</button>
      </section>
    );
  }
  if (phase === "wait") {
    return <section><WaitCard wait={wait} what="Fix with AI" onRetry={start} picked={model !== "auto"} /></section>;
  }

  const bySeverity = (s) => findings.filter((f) => f.severity === s).length;
  const files = new Set(chosen.map((f) => f.file)).size;
  return (
    <section>
      <div className="pane-head">
        <div>
          <h3>Findings</h3>
          <p className="fix-summary">{proposal.summary || (findings.length ? "" : "No problems found.")}</p>
          <div className="badges">
            {["high", "medium", "low"].map((s) => bySeverity(s) > 0 && <span key={s} className={`sev ${s}`}>{bySeverity(s)} {s}</span>)}
            {ready.length > 0 && <span className="badge good">{ready.length} with a fix</span>}
          </div>
          <p className="muted small"><Coverage proposal={proposal} /></p>
        </div>
        <div className="actions"><button type="button" className="ghost" onClick={start}>Run again</button></div>
      </div>

      <div className="fix-toolbar">
        <span className="muted small">
          {chosen.length ? `${plural(chosen.length, "fix", "fixes")} selected in ${plural(files, "file")}` : "No fixes selected"}
        </span>
        <span className="toolbar-links">
          <button type="button" className="linkish" onClick={() => setSelected(new Set(ready.map((f) => f.id)))}>Select all fixable</button>
          <button type="button" className="linkish" onClick={() => setSelected(new Set())}>Clear selection</button>
        </span>
      </div>
      <ul className="findings">
        {findings.length
          ? findings.map((f) => <Finding key={f.id} finding={f} proposal={proposal} checked={selected.has(f.id)} onToggle={toggle} />)
          : <li className="empty">No bugs, security issues or quality problems were found in the reviewed files. 🎉</li>}
      </ul>
      <ScannerNotes proposal={proposal} />

      {ready.length > 0 && proposal.pull_requests_enabled === false && (
        <div className="pr-box" ref={prBox}>
          <h3>Get these fixes</h3>
          <p className="notice">
            <strong>{proposal.repository}</strong> doesn't accept pull requests on GitHub: its maintainers turned them off,
            usually because the project takes changes through its own tracker. Download the selected fixes as a patch,
            then send them the way the project's contributing guide asks.
          </p>
          <div className="pr-actions">
            <button type="button" className="primary" disabled={selected.size === 0 || patchBusy} onClick={downloadPatch}>
              {patchBusy ? "Preparing…" : `Download patch${selected.size ? ` with ${plural(selected.size, "fix", "fixes")}` : ""}`}
            </button>
            <span className="muted small">{selected.size ? <>Apply it with <code>git apply</code>.</> : "Select at least one fix."}</span>
          </div>
        </div>
      )}

      {ready.length > 0 && proposal.pull_requests_enabled !== false && (
        <div className="pr-box" ref={prBox}>
          <h3>Open a pull request</h3>
          <label htmlFor="pr-title" className="field-label">Title</label>
          <input id="pr-title" type="text" className="text-input" maxLength={120} autoComplete="off"
                 value={prTitle} placeholder={defaultTitle} onChange={(e) => setPrTitle(e.target.value)} />
          <p className="muted small">Opened from your GitHub account. If you can't push to this repository,
            it's forked to your account first. Nothing is merged: the maintainers review it.</p>
          <PrActions account={account} count={selected.size} busy={pr.state === "running"} onSignIn={signIn} onOpen={openPullRequest} />
          <p className="muted small patch-alt">
            Prefer to apply them yourself?{" "}
            <button type="button" className="linkish" disabled={selected.size === 0 || patchBusy} onClick={downloadPatch}>
              {patchBusy ? "Preparing patch…" : "Download the selected fixes as a patch"}
            </button>
          </p>
          <Steps labels={labels(PR_STEPS)} active={prStep} hidden={pr.state !== "running"} />
          {pr.state === "done" && <PrSuccess data={pr.data} />}
          {pr.state === "error" && <p className="fix-error">{pr.message}</p>}
        </div>
      )}
    </section>
  );
}

function PrActions({ account, count, busy, onSignIn, onOpen }) {
  if (!account.sign_in_available) {
    return <div className="pr-actions"><span className="muted small">GitHub sign-in isn't set up on this server, so pull requests can't be opened from here.</span></div>;
  }
  if (!account.signed_in) {
    return (
      <div className="pr-actions">
        <a className="primary" href="/auth/login" onClick={(e) => { e.preventDefault(); onSignIn(); }}>
          <GitHubIcon /> Sign in with GitHub to continue
        </a>
        <span className="muted small">Your selection is kept while you sign in.</span>
      </div>
    );
  }
  return (
    <div className="pr-actions">
      <button type="button" className="primary" disabled={count === 0 || busy} onClick={onOpen}>
        <GitHubIcon /> Open pull request{count ? ` with ${plural(count, "fix", "fixes")}` : ""}
      </button>
      <span className="muted small">{count ? `As ${account.user.login}` : "Select at least one fix."}</span>
    </div>
  );
}

function PrSuccess({ data }) {
  return (
    <div className="pr-success">
      <span className="tick" aria-hidden="true">✓</span>
      <div>
        <h4>Pull request #{data.number} opened</h4>
        <p>{data.title}</p>
        <p className="muted small">
          Branch <code>{data.branch}</code>
          {data.forked && <> on your fork <code>{data.head_repository}</code></>}
          {" · "}{plural(data.files_changed.length, "file")} changed
        </p>
        {data.skipped?.length > 0 && (
          <>
            <p className="small">Left out:</p>
            <ul className="small">{data.skipped.map((s) => <li key={s.id}>{s.id}: {s.reason}</li>)}</ul>
          </>
        )}
        <p><ExternalLink className="primary small-btn" href={safeGitHub(data.url)}>View pull request ↗</ExternalLink></p>
      </div>
    </div>
  );
}

function Coverage({ proposal: p }) {
  const read = p.files_reviewed.length;
  const partial = p.partial_files || [];
  return (
    <>
      {p.files_scanned && p.files_scanned > read
        ? `Pattern scanner checked ${p.files_scanned} files; the AI read the ${read} riskiest`
        : `The AI read ${plural(read, "file")}`}
      {partial.length > 0 && ` (${partial.length} as excerpts around flagged lines)`}
      {": "}
      {p.files_reviewed.map((f, i) => (
        <span key={f}>{i > 0 && ", "}{f}{partial.includes(f) && <span className="muted"> (excerpt)</span>}</span>
      ))}
      {` · ${p.model}`}<FallbackBadge show={p.ai_fallback} />
      {p.checked_by ? ` · fixes double-checked by ${p.checked_by}` : <> · <span className="warn-text">fixes not double-checked this time</span></>}
    </>
  );
}

const Finding = memo(function Finding({ finding: f, proposal, checked, onToggle }) {
  const fixable = f.status === "ready";
  return (
    <li className={`finding${fixable ? "" : " no-fix"}`}>
      <label className="finding-head">
        <input type="checkbox" disabled={!fixable} checked={checked} onChange={(e) => onToggle(f.id, e.target.checked)}
               aria-label={`Include fix: ${f.title}`} />
        <span className="finding-title">
          <Severity level={f.severity} />
          <span className="cat">{f.category}</span>
          <strong>{f.title}</strong>
        </span>
      </label>
      <div className="finding-body">
        <p className="where">
          <a href={fileLink(proposal, f)} target="_blank" rel="noopener noreferrer"><code>{f.file}{f.line ? `:${f.line}` : ""}</code> ↗</a>
        </p>
        {f.detail && <p>{f.detail}</p>}
        <Checks finding={f} />
        {fixable
          ? <details><summary>View change</summary><Diff text={f.diff} /></details>
          : (
            <>
              <p className="no-fix-note">{f.status === "no_fix" ? "No automatic fix" : "Left out"}: {f.reason || "fix this one by hand."}</p>
              {f.diff && <details><summary>View the change that was left out</summary><Diff text={f.diff} /></details>}
            </>
          )}
      </div>
    </li>
  );
});

function Checks({ finding: f }) {
  const chips = [
    f.syntax === "ok" && ["ok", "✓ Syntax OK", "The file still parses after this change."],
    f.check === "confirmed" && ["ok", "✓ Double-checked", "A second AI pass agreed with this fix."],
    f.check === "doubtful" && ["warn", "⚠ Check carefully", "A second AI pass was not sure. Read the note before including it."],
    f.behaviour_change && ["warn", "Changes behaviour", "Beyond the fix, this changes what users see or how other code calls it."],
  ].filter(Boolean);
  if (!chips.length && !f.check_note) return null;
  return (
    <>
      <div className="fix-checks">
        {chips.map(([tone, text, title]) => <span key={text} className={`fcheck ${tone}`} title={title}>{text}</span>)}
      </div>
      {f.check_note && f.check !== "wrong" && <p className="fix-check-note">{f.check_note}</p>}
    </>
  );
}

/** Coloured unified diff. */
const Diff = memo(function Diff({ text }) {
  return (
    <pre className="diff">
      {text.split("\n").map((line, i) => {
        const cls = line.startsWith("+++") || line.startsWith("---") ? "meta"
          : line.startsWith("@@") ? "hunk" : line.startsWith("+") ? "add" : line.startsWith("-") ? "del" : undefined;
        return <span key={i} className={cls}>{line || " "}</span>;
      })}
    </pre>
  );
});

function ScannerNotes({ proposal: p }) {
  const notes = p.scanner_notes || [];
  if (!notes.length) return null;
  return (
    <div className="scanner-notes">
      <details>
        <summary>Also worth a look: {plural(notes.length, "line")} flagged by the pattern scanner</summary>
        <p className="muted small">The AI didn't report these. Many are false alarms, so check them by hand.</p>
        <ul>
          {notes.map((n) => (
            <li key={`${n.file}:${n.line}:${n.rule || n.title}`}>
              <Severity level={n.severity} /> {n.title} — <a href={fileLink(p, n)} target="_blank" rel="noopener noreferrer"><code>{n.file}:{n.line}</code> ↗</a>
            </li>
          ))}
        </ul>
      </details>
    </div>
  );
}
