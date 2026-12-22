import { compact } from "./format.js";

/* Page numbers to show. Keeps a constant number of slots so buttons never jump:
   1 2 3 4 5 … 12  ·  1 … 5 6 7 … 12  ·  1 … 8 9 10 11 12 */
export function pageItems(current, total, siblings) {
  const slots = siblings * 2 + 5;
  if (total <= slots) return Array.from({ length: total }, (_, i) => i + 1);
  const range = (from, to) => Array.from({ length: to - from + 1 }, (_, i) => from + i);
  const leftDots = current - siblings > 3;
  const rightDots = current + siblings < total - 2;
  if (!leftDots) return [...range(1, 3 + siblings * 2), "…", total];
  if (!rightDots) return [1, "…", ...range(total - (2 + siblings * 2), total)];
  return [1, "…", ...range(current - siblings, current + siblings), "…", total];
}

/** Reports cached before pagination existed hold plain arrays. */
export function normaliseListing(kind, value) {
  if (Array.isArray(value)) {
    return { kind, items: value, page: 1, per_page: value.length || 10, total: value.length, total_pages: 1, has_next: false };
  }
  return value || { kind, items: [], page: 1, per_page: 10, total: 0, total_pages: 1, has_next: false };
}

export function countLabel(data) {
  if (data.turned_off) return "off";
  if (data.total !== null && data.total !== undefined) return compact(data.total);
  if (data.total_pages > 1) return `${compact((data.total_pages - 1) * data.per_page)}+`;
  if (data.has_next) return `${data.items.length}+`;
  return String(data.items.length);
}

/** Without a known last page, show what we can reach and hint that more exist. */
export function pagerModel(data, totals) {
  const known = data.total_pages || totals.total_pages || null;
  const last = known || (data.has_next ? data.page + 1 : data.page);
  return { current: data.page, last, known: Boolean(known), hasPrev: data.page > 1, hasNext: data.page < last };
}
