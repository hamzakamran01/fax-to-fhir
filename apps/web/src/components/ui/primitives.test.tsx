import { cleanup, fireEvent, render, screen } from '@testing-library/react';
import { afterEach, describe, expect, it, vi } from 'vitest';
import { Badge } from './badge';
import { Button } from './button';
import { Callout } from './callout';
import { EmptyState } from './empty-state';
import { Field, Input } from './input';
import { Progress } from './progress';
import { SegmentedControl } from './segmented-control';
import { Stat } from './stat';

afterEach(cleanup);

describe('Button', () => {
  it('is busy and disabled while loading', () => {
    const onClick = vi.fn();
    render(
      <Button loading onClick={onClick}>
        Approve
      </Button>,
    );
    const button = screen.getByRole('button', { name: 'Approve' });
    expect(button).toHaveProperty('disabled', true);
    expect(button.getAttribute('aria-busy')).toBe('true');
    fireEvent.click(button);
    expect(onClick).not.toHaveBeenCalled();
  });

  it('defaults to type="button" so it never submits a form by accident', () => {
    render(<Button>Save</Button>);
    expect(screen.getByRole('button').getAttribute('type')).toBe('button');
  });
});

describe('Field', () => {
  it('wires the label, hint and error to the control', () => {
    render(
      <Field label="Reason" hint="Shown in the audit log" error="Required">
        {(control) => <Input {...control} />}
      </Field>,
    );
    const input = screen.getByLabelText('Reason');
    expect(input.getAttribute('aria-invalid')).toBe('true');
    const described = input.getAttribute('aria-describedby') ?? '';
    const texts = described.split(' ').map((id) => document.getElementById(id)?.textContent);
    expect(texts).toEqual(['Shown in the audit log', 'Required']);
  });
});

describe('Callout', () => {
  it('announces danger and stays polite otherwise', () => {
    render(<Callout tone="danger" title="Write failed" />);
    expect(screen.getByRole('alert').textContent).toContain('Write failed');
    cleanup();
    render(<Callout title="Heads up" />);
    expect(screen.getByRole('note').textContent).toContain('Heads up');
  });
});

describe('SegmentedControl', () => {
  it('moves the selection with arrow keys and wraps', () => {
    const onChange = vi.fn();
    render(
      <SegmentedControl
        label="Density"
        value="a"
        onChange={onChange}
        segments={[
          { value: 'a', label: 'A' },
          { value: 'b', label: 'B' },
        ]}
      />,
    );
    const radios = screen.getAllByRole('radio');
    expect(radios.map((r) => r.getAttribute('tabindex'))).toEqual(['0', '-1']);
    fireEvent.keyDown(radios[0]!, { key: 'ArrowRight' });
    expect(onChange).toHaveBeenLastCalledWith('b');
    fireEvent.keyDown(radios[0]!, { key: 'ArrowLeft' });
    expect(onChange).toHaveBeenLastCalledWith('b');
  });
});

describe('display primitives', () => {
  it('Badge keeps the text when a dot is shown', () => {
    render(
      <Badge tone="success" dot>
        Written
      </Badge>,
    );
    expect(screen.getByText('Written')).toBeTruthy();
  });

  it('Progress clamps and reports its value', () => {
    render(<Progress value={150} max={100} label="Pages read" />);
    const bar = screen.getByRole('progressbar', { name: 'Pages read' });
    expect(bar.getAttribute('aria-valuenow')).toBe('150');
    expect((bar.firstElementChild as HTMLElement).style.width).toBe('100%');
  });

  it('Stat colors a fall as good when lower is better', () => {
    render(<Stat label="Failed writes" value={3} delta={-20} goodWhen="down" />);
    const delta = screen.getByText(/down from the previous period/).parentElement!;
    expect(delta.className).toContain('text-success-foreground');
  });

  it('EmptyState shows its title and action', () => {
    render(<EmptyState title="Queue is clear" action={<Button>Refresh</Button>} />);
    expect(screen.getByText('Queue is clear')).toBeTruthy();
    expect(screen.getByRole('button', { name: 'Refresh' })).toBeTruthy();
  });
});
