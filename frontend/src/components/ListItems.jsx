import { memo } from "react";
import { avatarSrc, compact, relativeTime, safeGitHub } from "../lib/format.js";

export const ActivityItem = memo(function ActivityItem({ item, isPr }) {
  return (
    <li>
      <span className={`state${isPr ? ` pr${item.draft ? " draft" : ""}` : ""}`} aria-hidden="true" />
      <div>
        <a className="title" href={safeGitHub(item.url)} target="_blank" rel="noopener noreferrer">
          {item.title} <span className="muted">#{item.number}</span>
        </a>
        <div className="meta">
          <span>{isPr ? (item.draft ? "Draft PR" : "Open PR") : "Opened"} {relativeTime(item.created_utc)} by {item.author || "unknown"}</span>
          {isPr && item.draft && <span>Draft</span>}
          {isPr && item.head && item.base && <span><code>{item.head}</code> → <code>{item.base}</code></span>}
          {!isPr && item.comments ? <span>💬 {item.comments}</span> : null}
          {(item.labels || []).map((l) => <span key={l} className="label">{l}</span>)}
        </div>
      </div>
    </li>
  );
});

const RUN_LABELS = {
  success: "Passing", failure: "Failing", cancelled: "Cancelled", skipped: "Skipped",
  timed_out: "Timed out", action_required: "Needs approval", neutral: "Neutral",
  startup_failure: "Startup failure", in_progress: "Running", queued: "Queued",
  waiting: "Waiting", pending: "Pending",
};

export const WorkflowItem = memo(function WorkflowItem({ item: wf }) {
  const run = wf.latest_run;
  const outcome = wf.state && wf.state !== "active" ? "disabled" : run ? (run.conclusion || run.status || "none") : "none";
  const label = outcome === "disabled" ? "Disabled" : run ? (RUN_LABELS[outcome] || outcome) : "No runs yet";
  const dot = outcome === "success" ? " success" : /failure|timed_out/.test(outcome) ? " failure" : "";
  const runLink = safeGitHub(run?.url, null);
  return (
    <li>
      <span className={`state wf${dot}`} aria-hidden="true" />
      <div>
        <a className="title" href={safeGitHub(wf.url, null) || runLink || "#"} target="_blank" rel="noopener noreferrer">{wf.name}</a>
        <div className="meta">
          <span className={`run ${outcome}`}>{label}</span>
          <code>{wf.path || ""}</code>
          {run && (
            <span>Last run {relativeTime(run.created_utc)}{run.event && ` on ${run.event}`}
              {run.branch && <> · <code>{run.branch}</code></>}</span>
          )}
          {runLink && <a href={runLink} target="_blank" rel="noopener noreferrer">View run ↗</a>}
        </div>
      </div>
    </li>
  );
});

export const PersonItem = memo(function PersonItem({ item: p, topCommits }) {
  const src = avatarSrc(p.avatar_url, 80);
  const width = Math.max(2, Math.round(((p.commits || 0) / (topCommits || 1)) * 100));
  return (
    <li>
      <a href={safeGitHub(p.url)} target="_blank" rel="noopener noreferrer">
        {src ? <img src={src} alt="" loading="lazy" width="40" height="40" /> : <span className="avatar" aria-hidden="true" />}
        <div>
          <strong>{p.login}{p.bot && <> <span className="label">bot</span></>}</strong>
          <span className="muted">{compact(p.commits)} commit{p.commits === 1 ? "" : "s"}</span>
          <div className="share" aria-hidden="true"><span style={{ width: `${width}%` }} /></div>
        </div>
      </a>
    </li>
  );
});
