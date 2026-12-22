import { lazy, Suspense } from "react";
import ErrorBoundary from "./components/ErrorBoundary.jsx";
import TopBar from "./components/TopBar.jsx";
import { AppProvider, useApp } from "./context/AppContext.jsx";
import { ToastProvider } from "./context/ToastContext.jsx";
import { useRoute } from "./hooks/useRoute.js";
import AnalyserPage from "./pages/AnalyserPage.jsx";

// Settings is split into its own chunk: most visits never open it.
const SettingsPage = lazy(() => import("./pages/SettingsPage.jsx"));

function Shell() {
  const { config } = useApp();
  const onSettings = useRoute().startsWith("/settings");
  return (
    <>
      <a className="skip" href="#main">Skip to content</a>
      <TopBar />
      <main id="main">
        <AnalyserPage active={!onSettings} />
        {onSettings && (
          <ErrorBoundary>
            <Suspense fallback={<p className="muted">Loading…</p>}><SettingsPage /></Suspense>
          </ErrorBoundary>
        )}
      </main>
      <footer className="footer">
        Reads public repositories only. Results are cached for {config.cache_minutes} minutes.
      </footer>
    </>
  );
}

export default function App() {
  return (
    <ToastProvider>
      <AppProvider>
        <Shell />
      </AppProvider>
    </ToastProvider>
  );
}
