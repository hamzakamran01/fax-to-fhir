'use client';

import { CircleAlert, Info, UserPlus, UserRoundCheck } from 'lucide-react';
import { Badge } from '@/components/ui/badge';
import { RadioCards } from '@/components/ui/radio-cards';
import { displayValue, type ReviewSegment } from '@/lib/review/types';
import type { ChoiceValue } from '@/lib/review/workspace';
import { cn } from '@/lib/utils';

const DECISION: Record<
  string,
  { text: string; tone: 'success' | 'warning' | 'primary' | 'neutral' }
> = {
  existing: { text: 'Matched an existing patient', tone: 'success' },
  possible_duplicate: { text: 'Possible duplicate: choose one', tone: 'warning' },
  new: { text: 'No matching patient found', tone: 'primary' },
  insufficient_data: { text: 'Not enough data to search', tone: 'neutral' },
};

function value(segment: ReviewSegment, path: string): string {
  return displayValue(segment.fields.find((f) => f.path === path)?.value ?? null);
}

export function PatientPanel({
  segment,
  choice,
  onChoose,
  disabled,
}: {
  segment: ReviewSegment;
  choice: ChoiceValue;
  onChoose: (choice: ChoiceValue) => void;
  disabled: boolean;
}) {
  const match = segment.match;
  const decision = DECISION[match?.decision ?? 'new'] ?? DECISION.new!;
  const name = [value(segment, 'patient.given_name'), value(segment, 'patient.family_name')]
    .filter(Boolean)
    .join(' ');
  const options = [
    ...(match?.candidates ?? []).map((c) => ({
      value: `existing:${c.fhir_id}`,
      label: (
        <span className="flex items-center gap-2">
          <UserRoundCheck className="text-success-foreground size-4" aria-hidden />
          <span className="font-mono text-xs">Patient/{c.fhir_id}</span>
          {c.fhir_id === match?.best_fhir_id ? <Badge tone="success">Best match</Badge> : null}
        </span>
      ),
      hint: `Match score ${Math.round(c.score * 100)} of 100`,
    })),
    {
      value: 'new',
      label: (
        <span className="flex items-center gap-2">
          <UserPlus className="text-primary size-4" aria-hidden /> Create a new patient
        </span>
      ),
      hint: 'Requires given name, family name and date of birth.',
    },
  ];
  const current =
    choice.kind === 'existing' ? `existing:${choice.id}` : choice.kind === 'new' ? 'new' : '';

  return (
    <div className="flex flex-col gap-4 p-4">
      <div className="bg-surface-muted border-border rounded-lg border p-3">
        <p className="text-muted-foreground text-xs font-medium">On the fax</p>
        <p className="mt-0.5 text-sm font-semibold">{name || 'Name not read'}</p>
        <dl className="text-muted-foreground mt-1 grid grid-cols-[auto_1fr] gap-x-3 gap-y-0.5 text-xs">
          <dt>Date of birth</dt>
          <FaxValue value={value(segment, 'patient.birth_date')} className="tabular-nums" />
          <dt>Sex</dt>
          <FaxValue value={value(segment, 'patient.sex')} className="capitalize" />
          <dt>Member ID</dt>
          <FaxValue value={value(segment, 'coverage.member_id')} className="font-mono" />
        </dl>
      </div>
      <div className="flex items-center justify-between gap-2">
        <h3 className="text-sm font-semibold">EHR patient</h3>
        <Badge tone={decision.tone}>{decision.text}</Badge>
      </div>
      {choice.kind === 'unset' ? (
        <p
          role="note"
          className="bg-warning-subtle text-warning-foreground flex gap-2 rounded-md px-3 py-2 text-xs"
        >
          <CircleAlert className="mt-0.5 size-3.5 shrink-0" aria-hidden />
          The matcher found more than one close patient. Compare them in the EHR and choose one, or
          create a new patient.
        </p>
      ) : null}
      <RadioCards
        label={`Patient for referral ${segment.segment_no}`}
        value={current}
        disabled={disabled}
        onChange={(v) =>
          onChoose(
            v === 'new' ? { kind: 'new' } : { kind: 'existing', id: v.slice('existing:'.length) },
          )
        }
        options={options}
      />
      <p className="text-subtle-foreground flex gap-1.5 text-[11px]">
        <Info className="mt-px size-3 shrink-0" aria-hidden />
        Matching is deterministic and read-only. Patients are never merged or created by name alone.
      </p>
    </div>
  );
}

/** A value read from the fax, or a quiet placeholder that skips the value's own styling. */
function FaxValue({ value, className }: { value: string; className: string }) {
  return value ? (
    <dd className={cn('text-foreground', className)}>{value}</dd>
  ) : (
    <dd className="text-subtle-foreground italic">Not read</dd>
  );
}
