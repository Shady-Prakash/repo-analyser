import { useEffect, useId, useRef, useState } from "react";
import { ChevronIcon } from "./Icons.jsx";

/**
 * A select with rich options (title, description, status), following the WAI-ARIA
 * listbox pattern: Enter, Space or ↓ opens it; ↑ ↓ Home End move; Enter or Space picks;
 * Escape or Tab closes. Typing a letter jumps to the next option starting with it.
 *
 * options: [{ value, label, description?, status?: { tone: "ok" | "warn" | "muted", text }, badge? }]
 */
export default function Select({ label, options, value, onChange, disabled = false, onOpen, renderValue, footer, className = "" }) {
  const id = useId();
  const [open, setOpen] = useState(false);
  const [active, setActive] = useState(0);
  const button = useRef(null);
  const list = useRef(null);
  const selectedIndex = Math.max(0, options.findIndex((o) => o.value === value));
  const selected = options[selectedIndex];

  const show = () => {
    if (disabled) return;
    setActive(selectedIndex);
    setOpen(true);
    onOpen?.();
  };
  const close = (refocus = true) => {
    setOpen(false);
    if (refocus) button.current?.focus();
  };
  const pick = (index) => {
    const option = options[index];
    if (option && !option.disabled) onChange(option.value);
    close();
  };

  useEffect(() => {
    if (!open) return undefined;
    list.current?.focus();
    const onOutside = (e) => {
      if (!list.current?.contains(e.target) && !button.current?.contains(e.target)) close(false);
    };
    document.addEventListener("pointerdown", onOutside);
    return () => document.removeEventListener("pointerdown", onOutside);
  }, [open]);  // eslint-disable-line react-hooks/exhaustive-deps

  // Keep the highlighted option in view in long lists.
  useEffect(() => {
    if (open) list.current?.querySelector(`[data-index="${active}"]`)?.scrollIntoView({ block: "nearest" });
  }, [open, active]);

  const onListKey = (e) => {
    const last = options.length - 1;
    const moves = { ArrowDown: Math.min(last, active + 1), ArrowUp: Math.max(0, active - 1), Home: 0, End: last };
    if (e.key in moves) { e.preventDefault(); setActive(moves[e.key]); }
    else if (e.key === "Enter" || e.key === " ") { e.preventDefault(); pick(active); }
    else if (e.key === "Escape") { e.preventDefault(); e.stopPropagation(); close(); }
    else if (e.key === "Tab") close(false);
    else if (e.key.length === 1 && /\S/.test(e.key)) {
      const letter = e.key.toLowerCase();
      const order = [...options.keys()].map((i) => (active + 1 + i) % options.length);
      const hit = order.find((i) => options[i].label.toLowerCase().startsWith(letter));
      if (hit !== undefined) setActive(hit);
    }
  };

  return (
    <div className={`select ${className}${open ? " open" : ""}`}>
      <span className="select-label" id={`${id}-label`}>{label}</span>
      <button type="button" ref={button} className="select-button" disabled={disabled}
              aria-haspopup="listbox" aria-expanded={open} aria-labelledby={`${id}-label ${id}-value`}
              onClick={() => (open ? close() : show())}
              onKeyDown={(e) => {
                if (!open && (e.key === "ArrowDown" || e.key === "ArrowUp")) { e.preventDefault(); show(); }
              }}>
        <span id={`${id}-value`} className="select-value">{renderValue ? renderValue(selected) : selected?.label}</span>
        <ChevronIcon />
      </button>
      {open && (
        <ul ref={list} className="select-list" role="listbox" tabIndex={-1} aria-labelledby={`${id}-label`}
            aria-activedescendant={`${id}-opt-${active}`} onKeyDown={onListKey}>
          {options.map((o, i) => (
            <li key={o.value} id={`${id}-opt-${i}`} data-index={i} role="option"
                aria-selected={o.value === value} aria-disabled={o.disabled || undefined}
                className={`select-option${i === active ? " active" : ""}`}
                onPointerMove={() => setActive(i)} onClick={() => pick(i)}>
              <span className="option-check" aria-hidden="true">{o.value === value ? "✓" : ""}</span>
              <span className="option-text">
                <span className="option-title">
                  {o.label}{o.badge && <span className="option-badge">{o.badge}</span>}
                </span>
                {o.description && <span className="option-desc">{o.description}</span>}
              </span>
              {o.status && <span className={`option-status ${o.status.tone}`}>{o.status.text}</span>}
            </li>
          ))}
          {footer && <li className="select-footer" role="presentation">{footer}</li>}
        </ul>
      )}
    </div>
  );
}
