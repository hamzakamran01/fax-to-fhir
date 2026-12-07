'use client';

import { useState } from 'react';
import {
  displayValue,
  FIELD_LABELS,
  type FieldValue,
  type ReviewField,
  SECTION_LABELS,
  sectionOf,
} from '@/lib/review/types';
import { cn } from '@/lib/utils';

const EDIT_ERRORS: Record<string, string> = {
  invalid_date: 'Use a valid date.',
  invalid_sex: 'Choose a listed value.',
  invalid_priority: 'Choose a listed value.',
  invalid_icd10: 'Use ICD-10 codes like R00.2, separated by commas.',
  too_long: 'That value is too long.',
  too_many_codes: 'Too many codes.',
  assigned_to_other: 'Another reviewer has this document.',
  not_in_queue: 'This document is no longer in review.',
};

function FieldInput({
  field,
  id,
  value,
  onChange,
}: {
  field: ReviewField;
  id: string;
  value: string;
  onChange: (v: string) => void;
}) {
  const common = {
    id,
    value,
    autoFocus: true,
    className: 'border-border w-full rounded border px-2 py-1 text-sm',
  };
  if (field.kind === 'sex') {
    return (
      <select {...common} onChange={(e) => onChange(e.target.value)}>
        <option value="">Not stated</option>
        {['female', 'male', 'other', 'unknown'].map((v) => (
          <option key={v} value={v}>
            {v}
          </option>
        ))}
      </select>
    );
  }
  if (field.kind === 'priority') {
    return (
      <select {...common} onChange={(e) => onChange(e.target.value)}>
        <option value="">Not stated (routine)</option>
        {['routine', 'urgent', 'stat'].map((v) => (
          <option key={v} value={v}>
            {v}
          </option>
        ))}
      </select>
    );
  }
  return (
    <input
      {...common}
      type={field.kind === 'date' ? 'date' : 'text'}
      onChange={(e) => onChange(e.target.value)}
    />
  );
}

export function FieldRow({
  field,
  segmentNo,
  documentId,
  active,
  editable,
  onSelect,
  onSaved,
}: {
  field: ReviewField;
  segmentNo: number;
  documentId: string;
  active: boolean;
  editable: boolean;
  onSelect: () => void;
  onSaved: (value: FieldValue) => void;
}) {
  const [editing, setEditing] = useState(false);
  const [draft, setDraft] = useState(displayValue(field.value));
  const [error, setError] = useState('');
  const [saving, setSaving] = useState(false);
  const inputId = `edit-${segmentNo}-${field.path}`;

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
    );
    setSaving(false);
    const body = (await response.json().catch(() => ({}))) as {
      value?: FieldValue;
      detail?: { reason?: string };
    };
    if (!response.ok) {
      setError(EDIT_ERRORS[body.detail?.reason ?? ''] ?? 'The change could not be saved.');
      return;
    }
    onSaved(body.value ?? null);
    setEditing(false);
  }

  const confidence = field.confidence === null ? null : Math.round(field.confidence * 100);
  return (
    <li
      className={cn(
        'border-border rounded-lg border p-2',
        active && 'ring-2 ring-blue-600',
        field.highlight && 'border-amber-400 bg-amber-50/60',
      )}
    >
      <div className="flex items-start justify-between gap-2">
        <button
          type="button"
          onClick={onSelect}
          aria-pressed={active}
          className="min-w-0 flex-1 text-left"
        >
          <span className="text-muted-foreground block text-xs">
            {FIELD_LABELS[field.path] ?? field.path}
            {field.critical ? ' (critical)' : ''}
          </span>
          <span className="block text-sm font-medium break-words">
            {displayValue(field.value) || <em className="text-muted-foreground">not found</em>}
          </span>
        </button>
        {editable && !editing ? (
          <button
            type="button"
            onClick={() => {
              setDraft(displayValue(field.value));
              setEditing(true);
              onSelect();
            }}
            className="border-border rounded border px-2 py-0.5 text-xs"
            aria-label={`Edit ${FIELD_LABELS[field.path] ?? field.path}`}
          >
            Edit
          </button>
        ) : null}
      </div>
      <div className="mt-1 flex flex-wrap gap-2 text-xs">
        {confidence !== null ? <span>confidence {confidence}%</span> : null}
        {field.highlight ? (
          <span className="rounded bg-amber-200 px-1 text-amber-950">
            check: {(field.reason ?? 'review').replaceAll('_', ' ')}
          </span>
        ) : null}
        {field.check?.status && field.check.status !== 'pass' ? (
          <span className="rounded bg-red-100 px-1 text-red-900">
            {field.check.status}
            {field.check.code ? `: ${field.check.code.replaceAll('_', ' ')}` : ''}
          </span>
        ) : null}
        {field.edited ? (
          <span className="text-muted-foreground">
            edited (read: {displayValue(field.model_value) || 'nothing'})
          </span>
        ) : null}
        {field.evidence.length === 0 && field.value !== null ? (
          <span className="text-muted-foreground">entered by a reviewer</span>
        ) : null}
      </div>
      {editing ? (
        <form
          className="mt-2 flex flex-col gap-1"
          onSubmit={(e) => {
            e.preventDefault();
            void save();
          }}
          onKeyDown={(e) => {
            if (e.key === 'Escape') {
              e.stopPropagation();
              setEditing(false);
            }
          }}
        >
          <label htmlFor={inputId} className="sr-only">
            New value for {FIELD_LABELS[field.path] ?? field.path}
          </label>
          <FieldInput field={field} id={inputId} value={draft} onChange={setDraft} />
          {error ? (
            <p role="alert" className="text-xs text-red-800">
              {error}
            </p>
          ) : null}
          <div className="flex gap-2">
            <button
              type="submit"
              disabled={saving}
              className="bg-primary text-primary-foreground rounded px-2 py-0.5 text-xs"
            >
              {saving ? 'Saving' : 'Save'}
            </button>
            <button
              type="button"
              onClick={() => setEditing(false)}
              className="border-border rounded border px-2 py-0.5 text-xs"
            >
              Cancel
            </button>
          </div>
        </form>
      ) : null}
    </li>
  );
}

export function groupBySection(fields: ReviewField[]): Array<[string, ReviewField[]]> {
  const groups = new Map<string, ReviewField[]>();
  for (const f of fields) {
    const key = sectionOf(f.path);
    groups.set(key, [...(groups.get(key) ?? []), f]);
  }
  return [...groups.entries()].map(([k, v]) => [SECTION_LABELS[k] ?? k, v]);
}
