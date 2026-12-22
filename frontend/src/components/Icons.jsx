// Inline SVG icons: no icon font or extra requests. All are decorative (aria-hidden).
const stroke = { fill: "none", stroke: "currentColor", strokeLinecap: "round", strokeLinejoin: "round" };

export const GitHubIcon = ({ className }) => (
  <svg className={className} viewBox="0 0 16 16" aria-hidden="true"><path fill="currentColor" d="M8 0C3.58 0 0 3.58 0 8c0 3.54 2.29 6.53 5.47 7.59.4.07.55-.17.55-.38 0-.19-.01-.82-.01-1.49-2.01.37-2.53-.49-2.69-.94-.09-.23-.48-.94-.82-1.13-.28-.15-.68-.52-.01-.53.63-.01 1.08.58 1.23.82.72 1.21 1.87.87 2.33.66.07-.52.28-.87.51-1.07-1.78-.2-3.64-.89-3.64-3.95 0-.87.31-1.59.82-2.15-.08-.2-.36-1.02.08-2.12 0 0 .67-.21 2.2.82.64-.18 1.32-.27 2-.27.68 0 1.36.09 2 .27 1.53-1.04 2.2-.82 2.2-.82.44 1.1.16 1.92.08 2.12.51.56.82 1.27.82 2.15 0 3.07-1.87 3.75-3.65 3.95.29.25.54.73.54 1.48 0 1.07-.01 1.93-.01 2.2 0 .21.15.46.55.38A8.013 8.013 0 0016 8c0-4.42-3.58-8-8-8z"/></svg>
);
export const ChevronIcon = () => (
  <svg className="chev" viewBox="0 0 12 12" aria-hidden="true"><path d="M3 4.5 6 7.5l3-3" {...stroke} strokeWidth="1.6"/></svg>
);
export const CodeIcon = () => (
  <svg viewBox="0 0 16 16" aria-hidden="true"><path d="M5.5 4 2 8l3.5 4M10.5 4 14 8l-3.5 4" {...stroke} strokeWidth="1.6"/></svg>
);
export const UserIcon = () => (
  <svg viewBox="0 0 16 16" aria-hidden="true"><circle cx="8" cy="5.5" r="2.8" {...stroke} strokeWidth="1.5"/><path d="M2.8 14c.6-2.6 2.7-4 5.2-4s4.6 1.4 5.2 4" {...stroke} strokeWidth="1.5"/></svg>
);
export const PullsIcon = () => (
  <svg viewBox="0 0 16 16" aria-hidden="true"><circle cx="4" cy="3.5" r="1.8" {...stroke} strokeWidth="1.4"/><circle cx="4" cy="12.5" r="1.8" {...stroke} strokeWidth="1.4"/><circle cx="12" cy="12.5" r="1.8" {...stroke} strokeWidth="1.4"/><path d="M4 5.3v5.4M12 10.7V6.5a2 2 0 0 0-2-2H7.5m1.5-2-2 2 2 2" {...stroke} strokeWidth="1.4"/></svg>
);
export const GaugeIcon = () => (
  <svg viewBox="0 0 16 16" aria-hidden="true"><path d="M2.5 11.5a5.5 5.5 0 1 1 11 0" {...stroke} strokeWidth="1.5"/><path d="M8 11.5 10.6 7" {...stroke} strokeWidth="1.5"/><circle cx="8" cy="11.5" r="1" fill="currentColor"/></svg>
);
export const GearIcon = () => (
  <svg viewBox="0 0 16 16" aria-hidden="true"><circle cx="8" cy="8" r="2.2" {...stroke} strokeWidth="1.4"/><path d="M8 1.8v1.6M8 12.6v1.6M3.6 3.6l1.1 1.1M11.3 11.3l1.1 1.1M1.8 8h1.6M12.6 8h1.6M3.6 12.4l1.1-1.1M11.3 4.7l1.1-1.1" {...stroke} strokeWidth="1.4"/></svg>
);
export const SignOutIcon = () => (
  <svg viewBox="0 0 16 16" aria-hidden="true"><path d="M6 2.5H3.5a1 1 0 0 0-1 1v9a1 1 0 0 0 1 1H6M10.5 11 13.5 8l-3-3M13.5 8H6" {...stroke} strokeWidth="1.5"/></svg>
);
export const ExternalIcon = () => (
  <svg className="ext" viewBox="0 0 12 12" aria-hidden="true"><path d="M4.5 2.5h5v5M9.5 2.5 3 9" {...stroke} strokeWidth="1.4"/></svg>
);
export const HourglassIcon = () => (
  <svg viewBox="0 0 24 24" aria-hidden="true"><path d="M7 3h10M7 21h10M8 3c0 4 4 5.5 4 9s-4 5-4 9M16 3c0 4-4 5.5-4 9s4 5 4 9" {...stroke} strokeWidth="1.7"/></svg>
);
export const RefreshIcon = () => (
  <svg viewBox="0 0 16 16" aria-hidden="true"><path d="M13.5 8a5.5 5.5 0 1 1-1.6-3.9M13.5 2.5v3h-3" {...stroke} strokeWidth="1.5"/></svg>
);
