import type { BrowseItem, BrowseSource } from "./browse";

/** What the Browse screen showed, kept while a model page is open so Back returns to the same search, results and scroll position. */
export interface BrowseMemo {
  key: string; sources: BrowseSource[]; q: string; sort: string; category: string; makes: boolean; days: number; savedOnly: boolean;
  items: BrowseItem[] | null; page: number; more: boolean; scroll: number; at: number;
}
const TTL = 30 * 60 * 1000;
let memo: BrowseMemo | null = null;
export const recallBrowse = (): BrowseMemo | null => (memo && Date.now() - memo.at < TTL ? memo : null);
export const rememberBrowse = (m: Omit<BrowseMemo, "at">) => { memo = { ...m, at: Date.now() }; };
export const resetBrowseMemo = () => { memo = null; };
