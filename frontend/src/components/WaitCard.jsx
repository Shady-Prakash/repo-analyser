import { useEffect, useRef, useState } from "react";
import { useToast } from "../context/ToastContext.jsx";
import { useNow } from "../hooks/timers.js";
import { clockTime, formatWait, spokenWait } from "../lib/format.js";
import { HourglassIcon } from "./Icons.jsx";

/* A countdown while every AI model is rate limited. The server decides when that is,
   so the page never keeps its own copy of a countdown between visits. */
export default function WaitCard({ wait, what, onRetry, picked = false }) {
  const toast = useToast();
  const [readyAt] = useState(() => Date.now() + wait.seconds * 1000);
  const button = useRef(null);
  const announced = useRef(false);
  const now = useNow(1000);
  const left = readyAt - now;
  const ready = left <= 0;
  const total = Math.max(1000, (wait.seconds || 60) * 1000);
  const daily = wait.scope === "day";

  useEffect(() => {
    if (!ready || announced.current) return;
    announced.current = true;
    toast(`${what} is ready again`);
    if (button.current?.offsetParent) button.current.focus({ preventScroll: true });
  }, [ready, what, toast]);

  return (
    <div className={`wait-card${ready ? " ready" : ""}`} role="status">
      <div className="wait-icon" aria-hidden="true"><HourglassIcon /></div>
      <div className="wait-body">
        <h4>{ready ? "The AI is ready again" : daily ? "The AI has reached today's free limit" : "The AI needs a short breather"}</h4>
        <p className="muted">{ready ? `${what} can run again now.` : `${what} will be ready again soon. Everything else on this page still works.`}</p>
        <div className="wait-clock">
          <span className="wait-time" aria-hidden="true">{ready ? "0:00" : formatWait(left)}</span>
          <span className="wait-at">{ready ? "ready now" : `left · ready around ${clockTime(readyAt)}`}</span>
        </div>
        <div className="wait-bar" aria-hidden="true">
          <span style={{ width: `${ready ? 100 : Math.min(100, 100 - (left / total) * 100)}%` }} />
        </div>
        <span className="sr-only">{ready ? `${what} is ready again.` : `Ready in about ${spokenWait(left)}.`}</span>
        <div className="wait-actions">
          <button type="button" ref={button} className="primary wait-retry" disabled={!ready} onClick={onRetry}>
            {ready ? "Try again now" : `Try again in ${formatWait(left)}`}
          </button>
          <span className="muted small wait-note">
            {picked && !ready
              ? <>The model you picked is busy. Choose <strong>Auto</strong> or another model above the search box to try now.</>
              : `Groq's free plan allows a set amount of AI use per ${daily ? "day" : "minute"}.`}
          </span>
        </div>
      </div>
    </div>
  );
}
