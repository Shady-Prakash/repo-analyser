import { useEffect, useState, useSyncExternalStore } from "react";

/** Seconds since `active` became true; resets each time it does. */
export function useElapsed(active) {
  const [seconds, setSeconds] = useState(0);
  useEffect(() => {
    if (!active) return undefined;
    const began = Date.now();
    const id = setInterval(() => setSeconds(Math.round((Date.now() - began) / 1000)), 500);
    return () => { clearInterval(id); setSeconds(0); };   // start from 0 next time
  }, [active]);
  return seconds;
}

/** Index of the current step of a [label, startsAtMs][] progress list. `steps` must be stable. */
export function useSteps(steps, active) {
  const [index, setIndex] = useState(0);
  useEffect(() => {
    if (!active) return undefined;
    const timers = steps.map(([, at], i) => setTimeout(() => setIndex(i), at));
    return () => { timers.forEach(clearTimeout); setIndex(0); };
  }, [steps, active]);
  return index;
}

/** The current time, re-read every `ms` while `active`. */
export function useNow(ms = 1000, active = true) {
  const [now, setNow] = useState(Date.now);
  useEffect(() => {
    if (!active) return undefined;
    const tick = () => setNow(Date.now());
    const first = setTimeout(tick, 0);   // catch up at once after a pause
    const id = setInterval(tick, ms);
    return () => { clearTimeout(first); clearInterval(id); };
  }, [ms, active]);
  return now;
}

export function useMediaQuery(query) {
  return useSyncExternalStore(
    (notify) => {
      const list = window.matchMedia(query);
      list.addEventListener("change", notify);
      return () => list.removeEventListener("change", notify);
    },
    () => window.matchMedia(query).matches,
  );
}

/** True while the browser tab is visible: polling pauses in background tabs. */
export function usePageVisible() {
  return useSyncExternalStore(
    (notify) => {
      document.addEventListener("visibilitychange", notify);
      return () => document.removeEventListener("visibilitychange", notify);
    },
    () => document.visibilityState === "visible",
  );
}
