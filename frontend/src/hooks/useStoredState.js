import { useCallback, useState } from "react";
import { readJson, writeJson } from "../lib/storage.js";

/** useState that is remembered in localStorage on this browser. */
export function useStoredState(key, initial) {
  const [value, setValue] = useState(() => readJson(localStorage, key, initial));
  const set = useCallback((next) => {
    setValue(next);
    writeJson(localStorage, key, next);
  }, [key]);
  return [value, set];
}
