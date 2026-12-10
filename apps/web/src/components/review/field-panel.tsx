'use client';

import { CircleAlert, Filter, Pencil, ScanSearch, TriangleAlert, Undo2 } from 'lucide-react';
import { useEffect, useRef, useState } from 'react';
import { Badge } from '@/components/ui/badge';
import { Button } from '@/components/ui/button';
import { Input, NativeSelect } from '@/components/ui/input';
import { Kbd } from '@/components/ui/kbd';
import { ConfidenceMeter } from '@/components/ui/meter';
import { checkBadge, fieldReasonLabel } from '@/lib/review/reasons';
import { fieldStats } from '@/lib/review/summary';
import {
  displayValue,
  FIELD_LABELS,
  type FieldValue,
  type ReviewField,
  type ReviewSegment,
  SECTION_LABELS,
  sectionOf,
} from '@/lib/review/types';
import { humanize } from '@/lib/ui/format';
import { cn } from '@/lib/utils';

const EDIT_ERRORS: Record<string, string> = {
  invalid_date: 'Enter a valid date.',
  invalid_sex: 'Choose one of the listed values.',
  invalid_priority: 'Choose one of the listed values.',
  invalid_icd10: 'Use ICD-10 codes such as R00.2, separated by commas.',
  too_long: 'That value is too long.',
  too_many_codes: 'Too many codes.',
  expected_text: 'Enter text.',
  assigned_to_other: 'Another reviewer has this document.',
  not_in_queue: 'This document is no longer in review.',
};

const OPTIONS: Partial<Record<ReviewField['kind'], Array<[string, string]>>> = {
  sex: [
    ['', 'Not stated'],
    ['female', 'Female'],
    ['male', 'Male'],
    ['other', 'Other'],
    ['unknown', 'Unknown'],
  ],
  priority: [
    ['', 'Not stated (routine)'],
    ['routine', 'Routine'],
    ['urgent', 'Urgent'],
    ['stat', 'STAT'],
  ],
};

function groupBySection(fields: ReviewField[]): Array<[string, ReviewField[]]> {
  const groups = new Map<string, ReviewField[]>();
  for (const f of fields) {
    const key = sectionOf(f.path);
    groups.set(key, [...(groups.get(key) ?? []), f]);
  }
  return [...groups.entries()].map(([k, v]) => [SECTION_LABELS[k] ?? humanize(k), v]);
}

function shown(value: FieldValue): string {
  const text = displayValue(value);
  return text;
}

function EditForm({
  field,
  segmentNo,
  documentId,
  onSaved,
  onCancel,
}: {
  field: ReviewField;
  segmentNo: number;
  documentId: string;
  onSaved: (value: FieldValue) => void;
  onCancel: () => void;
}) {
  const [draft, setDraft] = useState(shown(field.value));
  const [error, setError] = useState('');
  const [saving, setSaving] = useState(false);
  const id = `edit-${segmentNo}-${field.path}`;
  const errorId = `${id}-error`;
  const label = FIELD_LABELS[field.path] ?? field.path;
  const options = OPTIONS[field.kind];

  async function save() {
    setSaving(true);
    setError('');
    const response = await fetch(
      `/api/v1/documents/${documentId}/segments/${segmentNo}/fields/${field.path}`,
      {
        method: 'PUT',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ value: draft.trim() === '' ? null : draft }),
      },
    ).catch(() => null);
    setSaving(false);
    const body = (await response?.json().catch(() => ({}))) as {
      value?: FieldValue;
      detail?: { reason?: string };
    };
    if (!response?.ok) {
      setError(
        EDIT_ERRORS[body?.detail?.reason ?? ''] ??
          (response ? 'The change could not be saved.' : 'The server could not be reached.'),
      );
      return;
    }
    onSaved(body.value ?? null);
  }

  const common = {
    id,
    autoFocus: true,
    'aria-invalid': error ? true : undefined,
    'aria-describedby': error ? errorId : undefined,
  };
  return (
    <form
      className="mt-2 flex flex-col gap-2"
      onSubmit={(e) => {
        e.preventDefault();
        void save();
      }}
      onKeyDown={(e) => {
        if (e.key === 'Escape') {
          e.stopPropagation();
          onCancel();
        }
      }}
    >
      <label htmlFor={id} className="sr-only">
        New value for {label}
      </label>
      {options ? (
        <NativeSelect {...common} value={draft} onChange={(e) => setDraft(e.target.value)}>
          {options.map(([v, l]) => (
            <option key={v} value={v}>
              {l}
            </option>
          ))}
        </NativeSelect>
      ) : (
        <Input
          {...common}
          type={field.kind === 'date' ? 'date' : 'text'}
          value={draft}
          placeholder={field.kind === 'codes' ? 'R00.2, I10' : undefined}
          onChange={(e) => setDraft(e.target.value)}
        />
      )}
      {error ? (
        <p
          id={errorId}
          role="alert"
          className="text-danger-foreground flex items-center gap-1 text-xs"
        >
          <CircleAlert className="size-3.5" aria-hidden /> {error}
        </p>
      ) : null}
      <div className="flex items-center gap-2">
        <Button type="submit" size="sm" variant="primary" disabled={saving}>
          {saving ? 'Saving' : 'Save'}
        </Button>
        <Button size="sm" variant="ghost" onClick={onCancel}>
          Cancel
        </Button>
        <span className="text-subtle-foreground ml-auto text-[11px]">
          <Kbd>Enter</Kbd> save · <Kbd>Esc</Kbd> cancel
        </span>
      </div>
    </form>
  );
}

function FieldRow({
  field,
  segmentNo,
  documentId,
  active,
  editing,
  editable,
  onSelect,
  onEdit,
  onEditEnd,
  onSaved,
}: {
  field: ReviewField;
  segmentNo: number;
  documentId: string;
  active: boolean;
  editing: boolean;
  editable: boolean;
  onSelect: () => void;
  onEdit: () => void;
  onEditEnd: () => void;
  onSaved: (value: FieldValue) => void;
}) {
  const label = FIELD_LABELS[field.path] ?? field.path;
  const value = shown(field.value);
  const check = checkBadge(field.check);
  const rowRef = useRef<HTMLLIElement>(null);
  useEffect(() => {
    if (active) rowRef.current?.scrollIntoView({ block: 'nearest', behavior: 'smooth' });
  }, [active]);

  return (
    <li
      ref={rowRef}
      id={`field-${segmentNo}-${field.path}`}
      className={cn(
        'group relative border-l-2 px-4 py-2.5 transition-colors',
        active
          ? 'border-l-primary bg-primary-subtle/45'
          : 'hover:bg-surface-muted/70 border-l-transparent',
        !active && field.highlight && 'bg-warning-subtle/45',
      )}
    >
      <div className="flex items-start gap-3">
        <button
          type="button"
          onClick={onSelect}
          aria-pressed={active}
          aria-describedby={
            field.highlight && field.reason ? `flag-${segmentNo}-${field.path}` : undefined
          }
          className="grid min-w-0 flex-1 grid-cols-[minmax(7rem,38%)_1fr] items-baseline gap-x-3 text-left outline-none focus-visible:underline"
        >
          <span className="text-muted-foreground flex items-center gap-1 text-xs">
            {field.highlight ? (
              <TriangleAlert
                className="text-warning-foreground size-3.5 shrink-0"
                aria-label="Needs check"
              />
            ) : null}
            <span className="truncate">{label}</span>
            {field.critical ? (
              <span
                className="text-danger-foreground"
                aria-label="critical field"
                title="Critical field"
              >
                *
              </span>
            ) : null}
          </span>
          <span className="min-w-0 text-sm font-medium break-words">
            {value || <span className="text-subtle-foreground font-normal italic">Not found</span>}
          </span>
        </button>
        {editable && !editing ? (
          <Button
            variant="ghost"
            size="icon-sm"
            className="-my-1 opacity-60 group-hover:opacity-100 focus-visible:opacity-100"
            onClick={onEdit}
            aria-label={`Edit ${label}`}
          >
            <Pencil />
          </Button>
        ) : null}
      </div>
      <div className="mt-1 flex flex-wrap items-center gap-x-2 gap-y-1 pl-0 text-xs">
        {field.confidence !== null && !field.edited ? (
          <ConfidenceMeter value={field.confidence} />
        ) : null}
        {field.evidence.length === 0 && field.value !== null && !field.edited ? (
          <span className="text-subtle-foreground inline-flex items-center gap-1">
            <ScanSearch className="size-3" aria-hidden /> No location on the page
          </span>
        ) : null}
        {field.highlight && field.reason ? (
          <Badge id={`flag-${segmentNo}-${field.path}`} tone="warning">
            {fieldReasonLabel(field.reason)}
          </Badge>
        ) : null}
        {field.second_reading && !field.edited ? (
          <span className="text-muted-foreground">
            Second reading:{' '}
            <span className="text-foreground font-mono break-all">{field.second_reading}</span>
          </span>
        ) : null}
        {check ? <Badge tone={check.tone}>{check.text}</Badge> : null}
        {field.edited ? (
          <span className="text-muted-foreground inline-flex items-center gap-1">
            <Badge tone="primary">
              <Undo2 aria-hidden /> Edited
            </Badge>
            <span>
              read as <span className="line-through">{shown(field.model_value) || 'nothing'}</span>
            </span>
          </span>
        ) : null}
      </div>
      {editing ? (
        <EditForm
          field={field}
          segmentNo={segmentNo}
          documentId={documentId}
          onSaved={onSaved}
          onCancel={onEditEnd}
        />
      ) : null}
    </li>
  );
}

export function FieldPanel({
  segment,
  documentId,
  activePath,
  editingPath,
  editable,
  onSelect,
  onEdit,
  onEditEnd,
  onSaved,
}: {
  segment: ReviewSegment;
  documentId: string;
  activePath: string | null;
  editingPath: string | null;
  editable: boolean;
  onSelect: (path: string) => void;
  onEdit: (path: string) => void;
  onEditEnd: () => void;
  onSaved: (path: string, value: FieldValue) => void;
}) {
  const [flaggedOnly, setFlaggedOnly] = useState(false);
  const stats = fieldStats(segment);
  const fields = flaggedOnly
    ? segment.fields.filter((f) => f.highlight || f.path === activePath)
    : segment.fields;

  return (
    <div className="flex flex-col">
      <div className="border-border flex items-center gap-2 border-b px-4 py-2.5 text-xs">
        <span className="text-warning-foreground inline-flex items-center gap-1 font-medium">
          <TriangleAlert className="size-3.5" aria-hidden /> {stats.flagged} to check
        </span>
        <span className="text-muted-foreground">·</span>
        <span className="text-muted-foreground">{stats.edited} edited</span>
        <span className="text-muted-foreground">·</span>
        <span className="text-muted-foreground">{stats.empty} empty</span>
        <Button
          variant={flaggedOnly ? 'subtle' : 'ghost'}
          size="sm"
          className="ml-auto h-7"
          aria-pressed={flaggedOnly}
          onClick={() => setFlaggedOnly((v) => !v)}
          disabled={stats.flagged === 0 && !flaggedOnly}
        >
          <Filter aria-hidden /> Flagged only
        </Button>
      </div>
      {segment.missing.length ? (
        <div
          role="note"
          className="bg-warning-subtle text-warning-foreground border-border flex gap-2 border-b px-4 py-2.5 text-xs"
        >
          <CircleAlert className="mt-0.5 size-3.5 shrink-0" aria-hidden />
          <span>
            <span className="font-semibold">Required for this referral but not found: </span>
            {segment.missing.map((m) => FIELD_LABELS[m.field_path] ?? m.field_path).join(', ')}.
          </span>
        </div>
      ) : null}
      {groupBySection(fields).map(([section, items]) => (
        <section key={section} aria-label={section}>
          <h3 className="bg-surface-muted/80 text-muted-foreground border-border sticky top-0 z-[1] border-y px-4 py-1.5 text-[11px] font-semibold tracking-wider uppercase backdrop-blur">
            {section}
          </h3>
          <ul className="divide-border divide-y">
            {items.map((f) => (
              <FieldRow
                key={f.path}
                field={f}
                segmentNo={segment.segment_no}
                documentId={documentId}
                active={activePath === f.path}
                editing={editingPath === f.path}
                editable={editable}
                onSelect={() => onSelect(f.path)}
                onEdit={() => onEdit(f.path)}
                onEditEnd={onEditEnd}
                onSaved={(v) => onSaved(f.path, v)}
              />
            ))}
          </ul>
        </section>
      ))}
      {fields.length === 0 ? (
        <p className="text-muted-foreground px-4 py-8 text-center text-sm">
          No flagged fields left.
        </p>
      ) : null}
    </div>
  );
}
