import { memo } from "react";
import { GitHubIcon } from "./Icons.jsx";
import ModelPicker from "./ModelPicker.jsx";

const EXAMPLES = ["expressjs/express", "pallets/flask", "gin-gonic/gin"];

export default function SearchForm({
  value, onChange, onSubmit, error, busy, inputRef,
  useAi, onUseAi, aiAvailable, samples, onSamples, recent, onPick, onClearRecent, model, onModel,
}) {
  return (
    <section className="hero">
      <h1>Understand any GitHub repository in a minute</h1>
      <p className="lede">See its structure, tests, CI and dependencies at a glance, then read an AI review with prioritised improvements.</p>

      <form className="search" autoComplete="off" noValidate onSubmit={(e) => { e.preventDefault(); onSubmit(); }}>
        <label htmlFor="repo" className="sr-only">Public GitHub repository</label>
        <div className={`field${error ? " invalid" : ""}`}>
          <GitHubIcon className="field-icon" />
          <input id="repo" ref={inputRef} name="repository" type="text" required value={value}
                 onChange={(e) => onChange(e.target.value)}
                 placeholder="owner/repo or https://github.com/owner/repo"
                 spellCheck="false" autoCapitalize="off" aria-describedby="hint" aria-invalid={error ? "true" : undefined} />
          <button type="submit" className={`primary${busy ? " busy" : ""}`} disabled={busy}>
            <span className="btn-label">{busy ? "Analysing" : "Analyse"}</span>
            <span className="spinner" aria-hidden="true" />
          </button>
        </div>
        {error
          ? <p id="hint" className="hint error">{error}</p>
          : <p id="hint" className="hint">Press <kbd>/</kbd> to focus · <kbd>Enter</kbd> to analyse</p>}

        <div className="options">
          <label className="switch">
            <input type="checkbox" checked={useAi && aiAvailable} disabled={!aiAvailable} onChange={(e) => onUseAi(e.target.checked)} />
            <span className="track" aria-hidden="true" />
            <span>AI review {!aiAvailable && <span className="muted small">(off: add GROQ_API_KEY to the server)</span>}</span>
          </label>
          <ModelPicker value={model} onChange={onModel} disabled={!useAi || !aiAvailable} />
          <label className="switch">
            <input type="checkbox" checked={samples} onChange={(e) => onSamples(e.target.checked)} />
            <span className="track" aria-hidden="true" />
            <span>Read key files</span>
          </label>
        </div>
      </form>

      <ChipRow label="Try" repos={EXAMPLES} onPick={onPick} />
      {recent.length > 0 && (
        <ChipRow label="Recent" repos={recent} onPick={onPick}>
          <button type="button" className="linkish" onClick={onClearRecent}>Clear</button>
        </ChipRow>
      )}
    </section>
  );
}

const ChipRow = memo(function ChipRow({ label, repos, onPick, children }) {
  return (
    <div className="chips">
      <span className="chips-label">{label}</span>
      <div className="chip-row">
        {repos.map((repo) => <button key={repo} type="button" className="chip" onClick={() => onPick(repo)}>{repo}</button>)}
      </div>
      {children}
    </div>
  );
});
