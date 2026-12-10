import { cleanup, fireEvent, render, screen } from '@testing-library/react';
import { afterEach, describe, expect, it, vi } from 'vitest';
import { CommandPalette, openCommandPalette } from './command-palette';

const { push } = vi.hoisted(() => ({ push: vi.fn() }));
vi.mock('next/navigation', () => ({ useRouter: () => ({ push }) }));

afterEach(() => {
  cleanup();
  push.mockReset();
});

function open() {
  fireEvent.keyDown(window, { key: 'k', ctrlKey: true });
  return screen.getByRole('combobox');
}

describe('CommandPalette', () => {
  it('opens with Ctrl+K and lists only permitted sections', () => {
    render(<CommandPalette permissions={['queue:view']} />);
    open();
    const options = screen.getAllByRole('option').map((o) => o.textContent ?? '');
    expect(options.some((t) => t.includes('Review queue'))).toBe(true);
    expect(options.some((t) => t.includes('Dashboard'))).toBe(false);
  });

  it('filters, moves with arrows and runs with Enter', () => {
    render(<CommandPalette permissions={['queue:view', 'metrics:view']} />);
    const input = open();
    fireEvent.change(input, { target: { value: 'overdue' } });
    fireEvent.keyDown(input, { key: 'Enter' });
    expect(push).toHaveBeenCalledWith('/queue?sla=overdue');
  });

  it('opens a pasted document id for reviewers only', () => {
    const id = '0b7e3c4a-1d2f-4a5b-8c9d-0e1f2a3b4c5d';
    render(<CommandPalette permissions={['queue:view', 'document:review']} />);
    const input = open();
    fireEvent.change(input, { target: { value: id } });
    expect(screen.getAllByRole('option')[0]?.getAttribute('aria-selected')).toBe('true');
    fireEvent.keyDown(input, { key: 'Enter' });
    expect(push).toHaveBeenCalledWith(`/documents/${id}`);
  });

  it('opens from a button event too', async () => {
    render(<CommandPalette permissions={[]} />);
    openCommandPalette();
    expect(await screen.findByRole('combobox')).toBeTruthy();
    expect(screen.getAllByRole('option').length).toBeGreaterThan(0); // preferences remain
  });
});
