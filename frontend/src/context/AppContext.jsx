import { createContext, useCallback, useContext, useEffect, useMemo, useRef, useState } from "react";
import { api } from "../lib/api.js";
import { PENDING_FIX_KEY, writeJson } from "../lib/storage.js";
import { useToast } from "./ToastContext.jsx";

const AppContext = createContext(null);
const SIGNED_OUT = { signed_in: false, user: null, sign_in_available: false };

export function AppProvider({ children }) {
  const toast = useToast();
  const [config, setConfig] = useState({ loaded: false, cache_minutes: 10 });
  const [account, setAccount] = useState({ ...SIGNED_OUT, loaded: false });
  // Fix with AI registers a getter here, so its selection survives the GitHub sign-in round trip.
  const pendingFix = useRef(null);

  useEffect(() => {
    Promise.allSettled([api("/api/config"), api("/api/me")]).then(([cfg, me]) => {
      setConfig({ ...(cfg.value || {}), loaded: true, cache_minutes: cfg.value?.cache_minutes ?? 10 });
      setAccount({ ...SIGNED_OUT, ...(me.value || {}), loaded: true });
    });
  }, []);

  const refreshConfig = useCallback(() => {
    api("/api/config").then((cfg) => setConfig((c) => ({ ...c, ...cfg }))).catch(() => {});
  }, []);

  const signIn = useCallback(() => {
    const pending = pendingFix.current?.();
    const url = new URL(location.href);
    if (pending) {
      writeJson(sessionStorage, PENDING_FIX_KEY, pending);
      url.searchParams.set("tab", "fix");
    }
    url.searchParams.delete("signin");
    location.href = `/auth/login?next=${encodeURIComponent(url.pathname + url.search)}`;
  }, []);

  const signOut = useCallback(async () => {
    await api("/auth/logout", { method: "POST", sameSite: true }).catch(() => {});
    setAccount((a) => ({ ...a, signed_in: false, user: null }));
    toast("Signed out of GitHub on Repo Analyser");
  }, [toast]);

  const sessionExpired = useCallback(() => setAccount((a) => ({ ...a, signed_in: false, user: null })), []);

  const value = useMemo(() => ({
    config, account, signIn, signOut, sessionExpired, refreshConfig,
    registerPendingFix: (getter) => { pendingFix.current = getter; },
  }), [config, account, signIn, signOut, sessionExpired, refreshConfig]);

  return <AppContext.Provider value={value}>{children}</AppContext.Provider>;
}

export function useApp() {
  const value = useContext(AppContext);
  if (!value) throw new Error("useApp must be used inside <AppProvider>");
  return value;
}
