import { memo, useCallback, useEffect, useRef, useState } from "react";
import { usePageVisible, useNow } from "../hooks/timers.js";
import { api } from "../lib/api.js";
import { clockTime, compact, formatWait, number, plural } from "../lib/format.js";
import { Meter } from "./common.jsx";
import { RefreshIcon } from "./Icons.jsx";

const REFRESH_MS = 30000;

/** Token usage for every AI model: per-day limit, used and remaining, refreshed while visible. */
export default function UsagePanel() {
  const [usage, setUsage] = useState(null);
  const [error, setError] = useState("");
  const [loading, setLoading] = useState(false);
  const [updatedAt, setUpdatedAt] = useState(null);
  const visible = usePageVisible();
  const now = useNow(1000);
  const abort = useRef(null);

  const load = useCallback(async () => {
    abort.current?.abort();
    const controller = new AbortController();
    abort.current = controller;
    setLoading(true);
    try {
      setUsage(await api("/api/usage", { signal: controller.signal }));
      setUpdatedAt(Date.now());
      setError("");
    } catch (err) {
      if (err.name !== "AbortError") setError(err.status === 401 ? "Your sign-in expired. Sign in again to see usage." : err.message || "Couldn't load usage.");
    } finally {
      if (abort.current === controller) setLoading(false);
    }
  }, []);

  useEffect(() => {
    if (!visible) return undefined;
    load();   // eslint-disable-line react-hooks/set-state-in-effect -- fetching is what this effect is for
    const id = setInterval(load, REFRESH_MS);
    return () => { clearInterval(id); abort.current?.abort(); };
  }, [visible, load]);

  const resetsIn = usage ? new Date(usage.resets_at).getTime() - now : 0;

  return (
    <section className="panel settings-card usage" aria-busy={loading}>
      <header className="settings-head">
        <div>
          <h2>Usage</h2>
          <p className="muted small">
            AI tokens used today by every model Repo Analyser can call, and how much of each daily allowance is left.
          </p>
        </div>
        <button type="button" className="ghost icon-btn" onClick={load} disabled={loading} title="Refresh now">
          <RefreshIcon /><span>{loading ? "Refreshing…" : "Refresh"}</span>
        </button>
      </header>

      {error && <p className="notice" role="alert">{error}</p>}
      {!usage && !error && <UsageSkeleton />}

      {usage && (
        <>
          <dl className="usage-tiles">
            <Tile label="Tokens today" value={compact(usage.total_tokens_today)} note="all models, everyone" />
            <Tile label="Your tokens today" value={compact(usage.you.tokens_today)} note={plural(usage.you.requests_today, "request")} />
            <Tile label="Models in the chain" value={usage.models.length} note={usage.models.filter((m) => !m.paused).length === usage.models.length ? "all available" : "some paused"} />
            <Tile label="Daily limits reset in" value={formatWait(resetsIn)} note={`at ${clockTime(new Date(usage.resets_at))} (midnight UTC)`} />
          </dl>

          <h3 className="usage-subhead">Models</h3>
          {usage.models.length === 0
            ? <p className="notice">No AI model is set up on this server (GROQ_API_KEY is missing).</p>
            : <ul className="usage-models">{usage.models.map((m) => <ModelCard key={m.id} model={m} now={now} />)}</ul>}

          <History days={usage.history} />

          <p className="muted small usage-foot">
            The allowance is shared by everyone using this Repo Analyser server, so other people's reviews count too.
            Counts are measured here, and corrected with Groq's own numbers whenever it reports a limit;
            Groq's day is rolling, so treat them as a close estimate.
            {updatedAt && <> Updated {Math.max(0, Math.round((now - updatedAt) / 1000))}s ago · refreshes every 30 s.</>}
          </p>
        </>
      )}
    </section>
  );
}

const Tile = ({ label, value, note }) => (
  <div className="tile"><dt>{label}</dt><dd>{value}</dd><span className="muted small">{note}</span></div>
);

const SOURCE = { groq: "Limit reported by Groq", config: "Limit from settings (USAGE_DAILY_TOKEN_LIMITS)" };

const ModelCard = memo(function ModelCard({ model: m, now }) {
  const pausedMs = m.paused ? new Date(m.paused.until).getTime() - now : 0;
  const status = m.paused && pausedMs > 0
    ? <span className="status warn">Paused · back in {formatWait(pausedMs)}</span>
    : m.requests_today ? <span className="status ok">Available</span> : <span className="status">Not used today</span>;

  return (
    <li className="model-card">
      <div className="model-head">
        <div>
          <strong className="model-name">{m.label}</strong>
          <span className="muted small">{m.role} · {m.provider}</span>
        </div>
        {status}
      </div>

      {m.unlimited ? (
        <p className="model-line"><span><strong>{number(m.tokens_today)}</strong> tokens today <span className="muted">· no daily limit: it runs on this machine</span></span></p>
      ) : m.daily_limit ? (
        <>
          <div className="model-line">
            <span><strong>{number(m.tokens_today)}</strong> <span className="muted">of {number(m.daily_limit)} tokens per day</span></span>
            <span className="muted">{m.used_percent}% used</span>
          </div>
          <Meter percent={m.used_percent} label={`${m.label}: ${m.used_percent}% of today's tokens used`} />
          <p className="model-remaining"><strong>{number(m.remaining)}</strong> tokens left today</p>
        </>
      ) : (
        <p className="model-line"><span><strong>{number(m.tokens_today)}</strong> tokens today <span className="muted">· daily limit not known yet</span></span></p>
      )}

      <dl className="model-stats">
        <div><dt>Requests today</dt><dd>{number(m.requests_today)}{m.requests_per_day ? <span className="muted"> / {compact(m.requests_per_day)}</span> : null}</dd></div>
        <div><dt>Tokens this minute</dt><dd>{m.tokens_per_minute ? <>{number(m.tokens_remaining_minute)}<span className="muted"> left of {compact(m.tokens_per_minute)}</span></> : "—"}</dd></div>
        <div><dt>Prompt / answer</dt><dd>{compact(m.prompt_tokens)} <span className="muted">/</span> {compact(m.completion_tokens)}</dd></div>
        <div><dt>Last used</dt><dd>{m.last_used ? clockTime(m.last_used * 1000) : "—"}</dd></div>
      </dl>
      {m.daily_limit_source && <p className="muted small">{SOURCE[m.daily_limit_source]}</p>}
    </li>
  );
});

function History({ days }) {
  if (!days?.length) return null;
  const max = Math.max(1, ...days.map((d) => d.tokens));
  const label = (day) => new Date(`${day}T00:00:00Z`).toLocaleDateString([], { weekday: "short", timeZone: "UTC" });
  return (
    <>
      <h3 className="usage-subhead">Last {plural(days.length, "day")}</h3>
      <ol className="usage-history" aria-label="Tokens used per day, all models">
        {days.map((d, i) => (
          <li key={d.day} title={`${d.day}: ${number(d.tokens)} tokens`}>
            <span className="h-value">{compact(d.tokens)}</span>
            <span className="h-bar"><span style={{ height: `${Math.max(2, (d.tokens / max) * 100)}%` }} className={i === days.length - 1 ? "today" : undefined} /></span>
            <span className="h-day">{i === days.length - 1 ? "Today" : label(d.day)}</span>
          </li>
        ))}
      </ol>
    </>
  );
}

const UsageSkeleton = () => (
  <div className="skeleton" aria-hidden="true">
    <div className="sk-grid"><div className="sk" /><div className="sk" /><div className="sk" /><div className="sk" /></div>
    <div className="sk sk-line" /><div className="sk sk-line short" />
  </div>
);
