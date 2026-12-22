import { useCallback, useState } from "react";
import { readJson, remove, writeJson } from "../lib/storage.js";

const KEY = "repo-analyser.recent";

/** The last few repositories analysed on this browser. */
export function useRecent(limit = 6) {
  const [recent, setRecent] = useState(() => readJson(localStorage, KEY, []));
  const add = useCallback((repo) => setRecent((list) => {
    const next = [repo, ...list.filter((r) => r.toLowerCase() !== repo.toLowerCase())].slice(0, limit);
    writeJson(localStorage, KEY, next);
    return next;
  }), [limit]);
  const clear = useCallback(() => { remove(localStorage, KEY); setRecent([]); }, []);
  return [recent, add, clear];
}
