'use client';

import { useState } from 'react';

/** Supervisor kill switch: pauses every FHIR write; approvals keep queueing. */
export function WritesControl({
  initialPaused,
  counts,
  canPause,
}: {
  initialPaused: boolean;
  counts: Record<string, number>;
  canPause: boolean;
}) {
  const [paused, setPaused] = useState(initialPaused);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState('');

  async function toggle() {
    setBusy(true);
    setError('');
    const response = await fetch('/api/v1/writes/paused', {
      method: 'PUT',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ paused: !paused }),
    }).catch(() => null);
    setBusy(false);
    if (response?.ok) setPaused(!paused);
    else setError('The switch could not be changed.');
  }

  return (
    <section
      aria-label="FHIR writes"
      className={`mt-4 flex flex-wrap items-center gap-3 rounded-lg border p-3 text-sm ${paused ? 'border-red-400 bg-red-50' : 'border-border'}`}
    >
      <p aria-live="polite">
        <strong>FHIR writes {paused ? 'paused' : 'running'}.</strong> {counts.pending ?? 0} queued,{' '}
        {counts.sending ?? 0} sending, {counts.failed ?? 0} failed.
      </p>
      {canPause ? (
        <button
          type="button"
          disabled={busy}
          onClick={() => void toggle()}
          aria-pressed={paused}
          className="border-border rounded-lg border px-3 py-1 disabled:opacity-50"
        >
          {paused ? 'Resume writes' : 'Pause all writes'}
        </button>
      ) : null}
      {error ? (
        <p role="alert" className="text-red-800">
          {error}
        </p>
      ) : null}
    </section>
  );
}
