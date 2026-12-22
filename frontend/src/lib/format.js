export const REPO_PATTERN = /^[\w-]+\/[\w.-]+$/;

/** "https://github.com/owner/repo/tree/main" → "owner/repo". */
export function normaliseRepo(value) {
  let v = String(value || "").trim().replace(/\/+$/, "").replace(/\.git$/, "");
  v = v.replace(/^(https?:\/\/)?(www\.)?github\.com\//i, "");
  const parts = v.split("/");
  if (parts.length > 2) v = parts.slice(0, 2).join("/");
  return v;
}

export const isValidRepo = (repo) => REPO_PATTERN.test(repo) && !/\/\.\.?$/.test(repo);

export function relativeTime(iso) {
  if (!iso) return "—";
  const days = Math.floor((Date.now() - new Date(iso).getTime()) / 86400000);
  if (days < 1) return "today";
  if (days < 30) return `${days}d ago`;
  if (days < 365) return `${Math.floor(days / 30)}mo ago`;
  return `${(days / 365).toFixed(1)}y ago`;
}

const compactFormat = new Intl.NumberFormat("en", { notation: "compact", maximumFractionDigits: 1 });
const fullFormat = new Intl.NumberFormat("en");
export const compact = (n) => (n === null || n === undefined ? "—" : compactFormat.format(n));
export const number = (n) => (n === null || n === undefined ? "—" : fullFormat.format(n));

export const plural = (n, word, many = `${word}s`) => `${n} ${n === 1 ? word : many}`;

/** 75 s → "1:15", 3725 s → "1:02:05". */
export function formatWait(ms) {
  const total = Math.max(0, Math.ceil(ms / 1000));
  const h = Math.floor(total / 3600), m = Math.floor((total % 3600) / 60), s = total % 60;
  const pad = (n) => String(n).padStart(2, "0");
  return h ? `${h}:${pad(m)}:${pad(s)}` : `${m}:${pad(s)}`;
}

/** For screen readers and prose: "less than a minute", "12 minutes", "2 hours 5 minutes". */
export function spokenWait(ms) {
  const minutes = Math.ceil(ms / 60000);
  if (minutes <= 1) return "less than a minute";
  if (minutes < 60) return `${minutes} minutes`;
  const h = Math.floor(minutes / 60), m = minutes % 60;
  return `${h} hour${h > 1 ? "s" : ""}${m ? ` ${m} minutes` : ""}`;
}

export const clockTime = (ms) => new Date(ms).toLocaleTimeString([], { hour: "numeric", minute: "2-digit" });

/** Only link to GitHub itself: report data comes from third-party repositories. */
export const safeGitHub = (url, fallback = "#") => (/^https:\/\/github\.com\//.test(url || "") ? url : fallback);

export function avatarSrc(url, size) {
  if (!/^https:\/\/avatars\.githubusercontent\.com\//.test(url || "")) return null;
  const src = new URL(url);
  src.searchParams.set("s", String(size));
  return src.href;
}
