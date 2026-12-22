import { useRef } from "react";

/** Accessible tabs: arrow keys, Home and End move between them (WAI-ARIA tabs pattern). */
export default function Tabs({ tabs, selected, onSelect, label }) {
  const refs = useRef({});
  const select = (id) => { onSelect(id); refs.current[id]?.focus(); };
  const onKeyDown = (e, index) => {
    const move = { ArrowRight: 1, ArrowLeft: -1 }[e.key];
    if (move) select(tabs[(index + move + tabs.length) % tabs.length].id);
    else if (e.key === "Home") select(tabs[0].id);
    else if (e.key === "End") select(tabs[tabs.length - 1].id);
  };
  return (
    <div className="tabs" role="tablist" aria-label={label}>
      {tabs.map((tab, index) => (
        <button key={tab.id} role="tab" id={`tab-${tab.id}`} aria-controls={`pane-${tab.id}`}
                ref={(el) => { refs.current[tab.id] = el; }}
                aria-selected={tab.id === selected} tabIndex={tab.id === selected ? 0 : -1}
                onClick={() => onSelect(tab.id)} onKeyDown={(e) => onKeyDown(e, index)}>
          {tab.label}{tab.count !== undefined && <> <span className="count">{tab.count}</span></>}
        </button>
      ))}
    </div>
  );
}

export function TabPanel({ id, selected, children, className = "panel" }) {
  return (
    <div id={`pane-${id}`} role="tabpanel" aria-labelledby={`tab-${id}`} className={className} hidden={!selected}>
      {children}
    </div>
  );
}
