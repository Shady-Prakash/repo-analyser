// localStorage/sessionStorage can throw (private mode, full quota): never let that break the page.
export function readJson(storage, key, fallback) {
  try { return JSON.parse(storage.getItem(key)) ?? fallback; } catch { return fallback; }
}
export function writeJson(storage, key, value) {
  try { storage.setItem(key, JSON.stringify(value)); } catch { /* ignore */ }
}
export function remove(storage, key) {
  try { storage.removeItem(key); } catch { /* ignore */ }
}

export const PENDING_FIX_KEY = "repo-analyser.pending-fix";
