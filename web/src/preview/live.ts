/** Live layer view: map the printer's layer onto the toolpath's layers, and the alpha rule for ghosted layers. */

/** Alpha (0–255) of segments above the live layer: drawn faint, not hidden. */
export const GHOST_ALPHA = 40;

/** The toolpath layer (1..n) for the printer's layer. The printer may count from 0 or 1 and its total
 *  may differ from the toolpath's `;LAYER_CHANGE` count, so it is scaled when both totals are known, then clamped. */
export function liveToToolpathLayer(printerLayer: number | null, printerTotal: number | null, n: number): number | null {
  if (printerLayer === null || !Number.isFinite(printerLayer) || n === 0) return null;
  const scaled = printerTotal && printerTotal > 0 && printerTotal !== n
    ? Math.round(printerLayer * n / printerTotal)
    : Math.round(printerLayer);
  return Math.min(n, Math.max(1, scaled));
}

/** Alpha code of the layer printing now: drawn solid but highlighted (the shader reads it as a mark, not as opacity). */
export const CURRENT_ALPHA = 250;

/** Write the alpha byte of each segment's RGBA colour: 0 for a hidden type/tool, GHOST_ALPHA from
 *  `ghostFrom` on (null: no ghosting), CURRENT_ALPHA from `currentFrom` up to `ghostFrom`, 255 otherwise.
 *  Hiding wins over both marks. */
export function paintAlpha(c: Uint8Array, type: ArrayLike<number>, tool: ArrayLike<number>,
  hiddenTypes: Set<number>, hiddenTools: Set<number>, ghostFrom: number | null, currentFrom: number | null = null) {
  const n = type.length;
  const hide = hiddenTypes.size > 0 || hiddenTools.size > 0;
  const ghost = ghostFrom === null ? n : ghostFrom;
  const current = currentFrom === null ? ghost : currentFrom;
  for (let i = 0; i < n; i++) {
    c[i * 4 + 3] = hide && (hiddenTypes.has(type[i]) || hiddenTools.has(tool[i])) ? 0
      : i >= ghost ? GHOST_ALPHA : i >= current ? CURRENT_ALPHA : 255;
  }
}
