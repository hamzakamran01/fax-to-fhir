/**
 * Screen geometry for an evidence box. OCR boxes hug the glyphs, so a border
 * drawn exactly on them cuts through ascenders and descenders. The box is
 * padded outward (about 2 pt on a letter page) and kept inside the page.
 */
export const PAD_X = 0.004;
export const PAD_Y = 0.003;
const MIN_SIZE = 0.004;

export interface BoxStyle {
  left: string;
  top: string;
  width: string;
  height: string;
}

export function paddedBox(
  bbox: [number, number, number, number],
): [number, number, number, number] {
  const [x0, y0, x1, y1] = bbox;
  const left = Math.max(0, x0 - PAD_X);
  const top = Math.max(0, y0 - PAD_Y);
  const right = Math.min(1, Math.max(x1 + PAD_X, left + MIN_SIZE));
  const bottom = Math.min(1, Math.max(y1 + PAD_Y, top + MIN_SIZE));
  return [left, top, right, bottom];
}

const pct = (v: number) => `${+(v * 100).toFixed(3)}%`;

export function boxStyle(bbox: [number, number, number, number]): BoxStyle {
  const [x0, y0, x1, y1] = paddedBox(bbox);
  return { left: pct(x0), top: pct(y0), width: pct(x1 - x0), height: pct(y1 - y0) };
}
