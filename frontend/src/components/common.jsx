import { memo } from "react";
import { avatarSrc } from "../lib/format.js";

/** A progress list: earlier steps ticked, the current one spinning. */
export const Steps = memo(function Steps({ labels, active, hidden = false }) {
  return (
    <ol className="steps" hidden={hidden}>
      {labels.map((label, i) => (
        <li key={label} className={i < active ? "done" : i === active ? "active" : undefined}>{label}</li>
      ))}
    </ol>
  );
});

export function Avatar({ user, large = false }) {
  const cls = large ? "avatar lg" : "avatar";
  const src = avatarSrc(user.avatar_url, large ? 80 : 52);
  return src
    ? <img className={cls} src={src} alt="" />
    : <span className={cls} aria-hidden="true">{(user.login || "?")[0].toUpperCase()}</span>;
}

export const ExternalLink = ({ href, className = "ghost", children }) => (
  <a className={className} href={href} target="_blank" rel="noopener noreferrer">{children}</a>
);

export function FallbackBadge({ show }) {
  if (!show) return null;
  return (
    <> <span className="fallback-badge" title="The main model had reached its free limit, so a backup model answered.">backup model</span></>
  );
}

export const Severity = ({ level }) => <span className={`sev ${level}`}>{level}</span>;

/** Meter for "used of limit". `tone` turns amber then red as it fills. */
export function Meter({ percent, label }) {
  const value = Math.max(0, Math.min(100, percent ?? 0));
  const tone = value >= 90 ? "bad" : value >= 70 ? "warn" : "ok";
  return (
    <div className={`meter ${tone}`} role="meter" aria-valuemin={0} aria-valuemax={100}
         aria-valuenow={Math.round(value)} aria-label={label}>
      <span style={{ width: `${value}%` }} />
    </div>
  );
}
