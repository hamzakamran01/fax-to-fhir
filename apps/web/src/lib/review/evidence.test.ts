import { describe, expect, it } from 'vitest';
import { boxStyle, paddedBox } from './evidence';

describe('evidence boxes', () => {
  it('pads a box outward', () => {
    const [x0, y0, x1, y1] = paddedBox([0.1, 0.2, 0.3, 0.22]);
    expect(x0).toBeCloseTo(0.096);
    expect(y0).toBeCloseTo(0.197);
    expect(x1).toBeCloseTo(0.304);
    expect(y1).toBeCloseTo(0.223);
  });

  it('stays on the page', () => {
    expect(paddedBox([0, 0, 1, 1])).toEqual([0, 0, 1, 1]);
  });

  it('gives a degenerate box a visible size', () => {
    const [x0, , x1] = paddedBox([0.5, 0.5, 0.5, 0.5]);
    expect(x1 - x0).toBeGreaterThanOrEqual(0.004);
  });

  it('renders percentages', () => {
    expect(boxStyle([0.1, 0.2, 0.3, 0.22])).toEqual({
      left: '9.6%',
      top: '19.7%',
      width: '20.8%',
      height: '2.6%',
    });
  });
});
