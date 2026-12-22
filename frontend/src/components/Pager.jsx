import { memo, useEffect, useRef } from "react";
import { useMediaQuery } from "../hooks/timers.js";
import { compact } from "../lib/format.js";
import { pageItems, pagerModel } from "../lib/pagination.js";

/** ‹ Prev 1 … 4 5 6 … 12 Next ›, with hover prefetch and arrow-key paging. */
export default memo(function Pager({ data, totals, noun, loadingPage, onGo, onPrefetch, label, focusToken }) {
  const narrow = useMediaQuery("(max-width: 560px)");
  const nav = useRef(null);
  const m = pagerModel(data, totals);

  // After a page change made from the pager, keep focus on the new current page.
  useEffect(() => {
    if (focusToken) nav.current?.querySelector('[aria-current="page"]')?.focus({ preventScroll: true });
  }, [focusToken]);

  if (!m.hasPrev && !m.hasNext) return null;

  const busy = loadingPage !== null;
  const start = (data.page - 1) * data.per_page + 1;
  const end = start + Math.max(data.items.length, 1) - 1;
  const hasTotal = totals.total !== null && totals.total !== undefined;
  const items = pageItems(m.current, m.last, narrow ? 0 : 1);
  if (!m.known && m.hasNext) items.push("…");

  const warm = (e) => {
    const button = e.target.closest("button[data-go]");
    if (button && !button.disabled) onPrefetch(Number(button.dataset.go));
  };
  const onKeyDown = (e) => {
    if (e.key === "ArrowLeft" && m.hasPrev) { e.preventDefault(); onGo(m.current - 1); }
    if (e.key === "ArrowRight" && m.hasNext) { e.preventDefault(); onGo(m.current + 1); }
  };

  return (
    <nav className="pager" aria-label={label} ref={nav} onPointerOver={warm} onFocus={warm} onKeyDown={onKeyDown}>
      <p className="pager-summary" aria-live="polite">
        {busy ? `Loading page ${loadingPage}…` : data.items.length
          ? <>Showing <strong>{start}–{end}</strong>{hasTotal && <> of <strong>{compact(totals.total)}</strong></>} {noun}</>
          : `Page ${data.page}`}
      </p>
      <ul className="pager-pages">
        <li>
          <button type="button" className="page-step" data-go={m.current - 1} disabled={!m.hasPrev || busy}
                  aria-label="Previous page" onClick={() => onGo(m.current - 1)}>
            <span aria-hidden="true">‹</span><span className="step-label">Prev</span>
          </button>
        </li>
        {items.map((n, i) => n === "…"
          ? <li key={`gap${i}`}><span className="page-gap" aria-hidden="true">…</span></li>
          : (
            <li key={n}>
              <button type="button" data-go={n} disabled={busy}
                      className={`page-num${n === m.current ? " current" : ""}${n === loadingPage ? " loading" : ""}`}
                      aria-current={n === m.current ? "page" : undefined}
                      aria-label={n === m.current ? `Page ${n}, current page` : `Go to page ${n}`}
                      onClick={() => onGo(n)}>
                {n === loadingPage ? <span className="spinner inline" aria-hidden="true" /> : n}
              </button>
            </li>
          ))}
        <li>
          <button type="button" className="page-step" data-go={m.current + 1} disabled={!m.hasNext || busy}
                  aria-label="Next page" onClick={() => onGo(m.current + 1)}>
            <span className="step-label">Next</span><span aria-hidden="true">›</span>
          </button>
        </li>
      </ul>
    </nav>
  );
});
