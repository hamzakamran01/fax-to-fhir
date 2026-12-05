import { render, screen } from '@testing-library/react';
import { describe, expect, it } from 'vitest';
import { SyntheticDataBanner } from './synthetic-data-banner';

describe('SyntheticDataBanner', () => {
  it('tells the user the data is synthetic', () => {
    render(<SyntheticDataBanner />);
    const note = screen.getByRole('note', { name: 'Synthetic data notice' });
    expect(note.textContent).toContain('synthetic');
  });
});
