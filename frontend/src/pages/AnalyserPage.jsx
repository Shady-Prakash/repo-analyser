import { useCallback, useEffect, useRef, useState } from "react";
import ErrorBoundary from "../components/ErrorBoundary.jsx";
import Result from "../components/Result.jsx";
import SearchForm from "../components/SearchForm.jsx";
import { ErrorPanel, LoadingPanel } from "../components/StatusPanels.jsx";
import { useApp } from "../context/AppContext.jsx";
import { useToast } from "../context/ToastContext.jsx";
import { useRecent } from "../hooks/useRecent.js";
import { useStoredState } from "../hooks/useStoredState.js";
import { AUTO } from "../components/ModelPicker.jsx";
import { api } from "../lib/api.js";
import { isValidRepo, normaliseRepo } from "../lib/format.js";

/** The home screen. It stays mounted while Settings is open, so a report is never lost. */
export default function AnalyserPage({ active }) {
  const { config } = useApp();
  const toast = useToast();
  // A share link (?repo=owner/name) fills the box straight away.
  const [input, setInput] = useState(() => new URLSearchParams(location.search).get("repo") || "");
  const [inputError, setInputError] = useState("");
  const [useAi, setUseAi] = useState(true);
  const [samples, setSamples] = useState(true);
  const [recent, addRecent, clearRecent] = useRecent();
  const [state, setState] = useState({ phase: "idle" });   // idle | loading | error | result
  const [result, setResult] = useState(null);              // { report, runId }
  const controller = useRef(null);
  const lastRequest = useRef(null);
  const inputRef = useRef(null);
  const aiAvailable = !config.loaded || config.ai_available !== false;
  const [storedModel, setModel] = useStoredState("repo-analyser.model", AUTO);
  // A model remembered from before that this server no longer offers falls back to Auto.
  const model = config.loaded && !(config.models || []).some((m) => m.id === storedModel) ? AUTO : storedModel;

  const validate = (value) => {
    const repo = normaliseRepo(value);
    if (isValidRepo(repo)) { setInputError(""); return repo; }
    setInputError(value.trim() ? "Enter a repository as owner/repo or a github.com URL." : "Enter a repository to analyse.");
    return null;
  };

  const analyse = useCallback(async (value, { ai = useAi } = {}) => {
    const repo = validate(value);
    if (!repo) { inputRef.current?.focus(); return null; }
    controller.current?.abort();
    const abort = new AbortController();
    controller.current = abort;
    const body = { repository: repo, use_ai: ai && aiAvailable, include_samples: samples, model };
    lastRequest.current = body;
    setState({ phase: "loading", body });
    try {
      const report = await api("/api/analyze", { method: "POST", body, signal: abort.signal });
      setResult((r) => ({ report, runId: (r?.runId || 0) + 1 }));
      setState({ phase: "result" });
      addRecent(report.facts.repository);
      const url = new URL(location.href);
      url.searchParams.set("repo", report.facts.repository);
      history.replaceState(null, "", url);
      if (report.cached) toast("Shown from cache");
      return report;
    } catch (err) {
      if (err.name === "AbortError") {
        setState((s) => (s.body === body ? { phase: result ? "result" : "idle" } : s));
        return null;
      }
      setState({ phase: "error", status: err.status ?? 0, detail: err.message });
      return null;
    } finally {
      if (controller.current === abort) controller.current = null;
    }
  }, [useAi, aiAvailable, samples, model, addRecent, toast, result]);

  const pick = (repo) => { setInput(repo); analyse(repo); };
  const rerunWithAi = () => {
    const repo = result.report.facts.repository;
    setUseAi(true);
    setInput(repo);
    analyse(repo, { ai: true });
  };

  // Open ?repo=owner/name straight away (share links, and coming back from sign-in).
  const booted = useRef(false);
  useEffect(() => {
    if (!config.loaded || booted.current) return;
    booted.current = true;
    const params = new URLSearchParams(location.search);
    if (params.get("signin") === "failed") toast("GitHub sign-in didn't complete. Try again.");
    const preset = params.get("repo");
    if (preset) analyse(preset);   // eslint-disable-line react-hooks/set-state-in-effect -- run a shared link once
  }, [config.loaded]);  // eslint-disable-line react-hooks/exhaustive-deps

  // Coming back from Settings: put the report's repository back in the address bar.
  useEffect(() => {
    if (!active || !result) return;
    const url = new URL(location.href);
    if (url.searchParams.get("repo") !== result.report.facts.repository) {
      url.searchParams.set("repo", result.report.facts.repository);
      history.replaceState(null, "", url);
    }
  }, [active, result]);

  // "/" focuses the search box; Escape cancels a running analysis.
  useEffect(() => {
    if (!active) return undefined;
    const onKey = (e) => {
      const typing = /^(INPUT|TEXTAREA|SELECT)$/.test(document.activeElement?.tagName);
      if (e.key === "/" && !typing) { e.preventDefault(); inputRef.current?.focus(); inputRef.current?.select(); }
      if (e.key === "Escape") controller.current?.abort();
    };
    document.addEventListener("keydown", onKey);
    return () => document.removeEventListener("keydown", onKey);
  }, [active]);

  return (
    <div hidden={!active}>
      <SearchForm value={input} inputRef={inputRef} error={inputError} busy={state.phase === "loading"}
        onChange={(v) => { setInput(v); if (inputError) validate(v); }} onSubmit={() => analyse(input)}
        useAi={useAi} onUseAi={setUseAi} aiAvailable={aiAvailable} samples={samples} onSamples={setSamples}
        recent={recent} onPick={pick} onClearRecent={clearRecent} model={model} onModel={setModel} />

      {state.phase === "loading" && (
        <LoadingPanel key={state.body.repository + state.body.use_ai} repo={state.body.repository}
          useAi={state.body.use_ai} samples={state.body.include_samples} onCancel={() => controller.current?.abort()} />
      )}
      {state.phase === "error" && (
        <ErrorPanel status={state.status} detail={state.detail}
          onRetry={() => { const repo = lastRequest.current?.repository || input; setInput(repo); analyse(repo); }} />
      )}
      {result && (
        <div hidden={state.phase !== "result"}>
          <ErrorBoundary>
            <Result key={result.report.facts.repository} report={result.report} runId={result.runId} onRerunWithAi={rerunWithAi} model={model} />
          </ErrorBoundary>
        </div>
      )}
    </div>
  );
}
