import { useEffect, useMemo, useRef } from "react";
import { useElapsed, useSteps } from "../hooks/timers.js";
import { Steps } from "./common.jsx";

export function LoadingPanel({ repo, useAi, samples, onCancel }) {
  const steps = useMemo(() => [
    ["Fetching repository details", 0],
    ["Scanning the file tree", 1200],
    ...(samples ? [["Reading key files", 2800]] : []),
    ...(useAi ? [["Writing the AI review", samples ? 5000 : 3000]] : []),
  ], [useAi, samples]);
  const active = useSteps(steps, true);
  const elapsed = useElapsed(true);
  const ref = useRef(null);
  useEffect(() => { ref.current?.scrollIntoView({ block: "nearest" }); }, []);

  return (
    <section ref={ref} className="panel" aria-live="polite" aria-busy="true">
      <div className="loading-head">
        <div>
          <h2 className="loading-title">Analysing <span>{repo}</span></h2>
          <p className="muted small">{elapsed}s elapsed</p>
        </div>
        <button type="button" className="ghost" onClick={onCancel}>Cancel</button>
      </div>
      <Steps labels={steps.map(([label]) => label)} active={active} />
      <div className="skeleton">
        <div className="sk sk-title" />
        <div className="sk-grid"><div className="sk" /><div className="sk" /><div className="sk" /><div className="sk" /></div>
        <div className="sk sk-line" /><div className="sk sk-line short" />
      </div>
    </section>
  );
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

export function ErrorPanel({ status, detail, onRetry }) {
  const [title, hint] = friendlyError(status, detail);
  const retry = useRef(null);
  useEffect(() => { retry.current?.focus(); }, []);
  return (
    <section className="panel error-panel" role="alert">
      <div className="error-icon" aria-hidden="true">!</div>
      <div>
        <h2>{title}</h2>
        {status !== 0 && detail && <p>{detail}</p>}
        <p className="muted small">{hint}</p>
        <button type="button" ref={retry} className="ghost" onClick={onRetry}>Try again</button>
      </div>
    </section>
  );
}
