import { useSyncExternalStore } from "react";

// A tiny router: the page has two screens, so a library would be overkill.
const EVENT = "repo-analyser:navigate";

const subscribe = (notify) => {
  window.addEventListener("popstate", notify);
  window.addEventListener(EVENT, notify);
  return () => {
    window.removeEventListener("popstate", notify);
    window.removeEventListener(EVENT, notify);
  };
};

export function navigate(path) {
  if (path === location.pathname + location.search) return;
  history.pushState(null, "", path);
  window.dispatchEvent(new Event(EVENT));
  window.scrollTo({ top: 0 });
}

export const useRoute = () => useSyncExternalStore(subscribe, () => location.pathname);
