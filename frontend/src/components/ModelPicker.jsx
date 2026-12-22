import { memo, useMemo } from "react";
import { useApp } from "../context/AppContext.jsx";
import Select from "./Select.jsx";

export const AUTO = "auto";

function statusOf(model) {
  const left = model.paused ? new Date(model.paused.until).getTime() - Date.now() : 0;
  if (left > 0) {
    const minutes = Math.ceil(left / 60000);
    const when = minutes < 60 ? `${minutes} min` : `${Math.floor(minutes / 60)} h ${minutes % 60 ? `${minutes % 60} min` : ""}`.trim();
    return { tone: "warn", text: `Busy · ${when}` };
  }
  return { tone: "ok", text: "Ready" };
}

/** Pick which AI model writes the review and the fixes. "Auto" uses the fallback chain. */
export default memo(function ModelPicker({ value, onChange, disabled }) {
  const { config, refreshConfig } = useApp();
  const models = useMemo(() => config.models || [], [config.models]);

  const options = useMemo(() => {
    const allBusy = models.length > 0 && models.every((m) => statusOf(m).tone === "warn");
    const first = models.find((m) => statusOf(m).tone === "ok");
    return [
      {
        value: AUTO, label: "Auto", badge: "Recommended",
        description: first
          ? `Uses ${first.label} now, and switches to a backup when a model is busy.`
          : "Tries each model in turn, switching to a backup when one is busy.",
        status: allBusy ? { tone: "warn", text: "All busy" } : { tone: "ok", text: "Ready" },
      },
      ...models.map((m) => ({
        value: m.id, label: m.label, status: statusOf(m),
        description: m.provider === "Ollama" ? `${m.role} · Ollama` : `${m.role} · ${m.provider}`,
      })),
    ];
  }, [models]);

  if (models.length < 2) return null;   // nothing to choose between

  return (
    <Select label="Model" className="model-picker" options={options} value={value} onChange={onChange}
            disabled={disabled} onOpen={refreshConfig}
            renderValue={(o) => (o?.value === AUTO ? "Auto" : o?.label)}
            footer="Picking one model turns off the automatic backup: if it's busy, you wait for it." />
  );
});
