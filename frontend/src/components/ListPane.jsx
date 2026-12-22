import { useCallback, useRef, useState } from "react";
import { useToast } from "../context/ToastContext.jsx";
import { api } from "../lib/api.js";
import { pagerModel } from "../lib/pagination.js";
import { ExternalLink } from "./common.jsx";
import Pager from "./Pager.jsx";

/**
 * One paged GitHub list (issues, pull requests, workflows, contributors).
 * Pages already loaded are kept, so going back is instant; hovering a page number
 * prefetches it, and one request per page is shared by clicks and prefetches.
 */
export default function ListPane({ repo, kind, first, title, subtitle, links, noun, empty, listClass = "items", renderItem }) {
  const toast = useToast();
  const pages = useRef(new Map([[1, first]]));
  const inflight = useRef(new Map());
  const listRef = useRef(null);
  const paneTop = useRef(null);
  const [data, setData] = useState(first);
  const [loadingPage, setLoadingPage] = useState(null);
  const [minHeight, setMinHeight] = useState(undefined);
  const [focusToken, setFocusToken] = useState(0);

  const fetchPage = useCallback((page) => {
    const known = pages.current.get(page);
    if (known) return Promise.resolve(known);
    if (inflight.current.has(page)) return inflight.current.get(page);
    const params = new URLSearchParams({ repository: repo, kind, page: String(page) });
    const request = api(`/api/list?${params}`)
      .then((result) => { pages.current.set(page, result); return result; })
      .catch((err) => { throw new Error(err.message || `Could not load page ${page}.`); })
      .finally(() => inflight.current.delete(page));
    inflight.current.set(page, request);
    return request;
  }, [repo, kind]);

  const show = (next) => {
    setMinHeight(undefined);
    setData(next);
    setFocusToken((t) => t + 1);
    const top = paneTop.current?.closest('[role="tabpanel"]');
    if (top && top.getBoundingClientRect().top < 0) top.scrollIntoView({ block: "start", behavior: "smooth" });
  };

  const goTo = async (page) => {
    if (page < 1 || page === data.page || loadingPage !== null) return;
    if (pages.current.has(page)) { show(pages.current.get(page)); return; }
    setMinHeight(listRef.current?.offsetHeight);   // keep the layout still while loading
    setLoadingPage(page);
    try {
      show(await fetchPage(page));
    } catch (err) {
      setMinHeight(undefined);
      toast(err.message);
    } finally {
      setLoadingPage(null);
    }
  };

  const prefetch = (page) => {
    if (page < 1 || pages.current.has(page) || page > pagerModel(data, first).last) return;
    fetchPage(page).catch(() => { /* a click retries and reports it */ });
  };

  return (
    <>
      <div className="pane-head" ref={paneTop}>
        <div>
          <h3>{title}</h3>
          <p className="muted small">{subtitle}</p>
        </div>
        <div className="actions">
          {(first.turned_off ? [] : links).map(([label, href, primary]) => (
            <ExternalLink key={label} href={href} className={primary ? "primary small-btn" : "ghost"}>{label}</ExternalLink>
          ))}
        </div>
      </div>
      <ul ref={listRef} className={`${listClass}${loadingPage !== null ? " is-loading" : ""}`}
          aria-busy={loadingPage !== null || undefined} style={{ minHeight }}>
        {first.turned_off
          ? <li className="empty">{first.turned_off}</li>
          : data.error && !data.items.length
          ? <li className="empty">{data.error}</li>
          : data.items.length
            ? data.items.map(renderItem)
            : <li className="empty">{data.page > 1 ? "Nothing more on this page." : empty}</li>}
      </ul>
      <Pager data={data} totals={first} noun={noun} loadingPage={loadingPage} label={`${title} pages`}
             onGo={goTo} onPrefetch={prefetch} focusToken={focusToken} />
    </>
  );
}
