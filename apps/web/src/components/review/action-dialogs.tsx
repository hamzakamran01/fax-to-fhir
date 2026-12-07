'use client';

import {
  CircleAlert,
  FileCheck2,
  LoaderCircle,
  ShieldCheck,
  UserPlus,
  UserRoundCheck,
} from 'lucide-react';
import { useState } from 'react';
import { Badge } from '@/components/ui/badge';
import { Button } from '@/components/ui/button';
import { Dialog, DialogBody, DialogContent, DialogFooter } from '@/components/ui/dialog';
import { RadioCards } from '@/components/ui/radio-cards';
import type { SegmentSummary } from '@/lib/review/summary';
import { REJECT_REASONS } from '@/lib/review/types';
import { initials } from '@/lib/ui/format';

const REJECT_HINTS: Record<string, string> = {
  not_a_referral: 'A fax that is not a referral (results, marketing, records).',
  duplicate: 'This referral was already received.',
  wrong_recipient: 'Meant for another clinic or provider.',
  unreadable: 'Too poor to read; ask the sender to fax again.',
  missing_information: 'Cannot be scheduled without more information.',
  patient_declined: 'The patient does not want this referral.',
  other: 'None of the above.',
};

function Problems({ lines }: { lines: string[] }) {
  if (lines.length === 0) return null;
  return (
    <div
      role="alert"
      className="bg-danger-subtle text-danger-foreground mb-4 flex gap-2 rounded-md px-3 py-2.5 text-sm"
    >
      <CircleAlert className="mt-0.5 size-4 shrink-0" aria-hidden />
      <ul className="space-y-0.5">
        {lines.map((l) => (
          <li key={l}>{l}</li>
        ))}
      </ul>
    </div>
  );
}

function Row({ label, children }: { label: string; children: React.ReactNode }) {
  return (
    <div className="grid grid-cols-[7.5rem_1fr] gap-3 py-1.5 text-sm">
      <dt className="text-muted-foreground">{label}</dt>
      <dd className="min-w-0 break-words">{children}</dd>
    </div>
  );
}

export function ApproveDialog({
  open,
  onOpenChange,
  summary,
  problems,
  busy,
  onConfirm,
}: {
  open: boolean;
  onOpenChange: (open: boolean) => void;
  summary: SegmentSummary[];
  problems: string[];
  busy: boolean;
  onConfirm: () => void;
}) {
  const edits = summary.reduce((n, s) => n + s.edits, 0);
  return (
    <Dialog open={open} onOpenChange={onOpenChange}>
      <DialogContent
        size="lg"
        title="Approve and write to the EHR"
        description="These records will be created in the EHR in one transaction, with a Provenance record naming you as the approver."
      >
        <DialogBody>
          <Problems lines={problems} />
          <div className="flex flex-col gap-4">
            {summary.map((s) => (
              <section key={s.segment_no} className="border-border rounded-lg border">
                <header className="bg-surface-muted border-border flex items-center justify-between rounded-t-lg border-b px-4 py-2">
                  <h3 className="flex items-center gap-2 text-sm font-semibold">
                    <FileCheck2 className="text-primary size-4" aria-hidden />
                    {summary.length > 1 ? `Referral ${s.segment_no}: ` : ''}
                    {s.referral.title}
                  </h3>
                  <Badge
                    tone={
                      s.referral.priority === 'routine'
                        ? 'neutral'
                        : s.referral.priority === 'stat'
                          ? 'solidDanger'
                          : 'warning'
                    }
                  >
                    {s.referral.priority === 'stat'
                      ? 'STAT'
                      : s.referral.priority.charAt(0).toUpperCase() + s.referral.priority.slice(1)}
                  </Badge>
                </header>
                <dl className="divide-border divide-y px-4 py-1">
                  <Row label="Patient">
                    {s.patient.kind === 'new' ? (
                      <span className="inline-flex flex-wrap items-center gap-2">
                        <UserPlus className="text-primary size-4" aria-hidden />
                        New patient: <strong>{s.patient.name}</strong>
                        {`, born ${s.patient.birthDate}`}
                      </span>
                    ) : s.patient.kind === 'existing' ? (
                      <span className="inline-flex items-center gap-2">
                        <UserRoundCheck className="text-success-foreground size-4" aria-hidden />
                        Existing <span className="font-mono text-xs">Patient/{s.patient.id}</span>
                      </span>
                    ) : (
                      <span className="text-danger-foreground">Not chosen yet</span>
                    )}
                  </Row>
                  <Row label="Reason">
                    {s.referral.reason || (
                      <span className="text-subtle-foreground">Not stated</span>
                    )}
                    {s.referral.codes ? (
                      <span className="text-muted-foreground font-mono text-xs">
                        {' '}
                        ({s.referral.codes})
                      </span>
                    ) : null}
                  </Row>
                  <Row label="Coverage">
                    {s.coverage ?? (
                      <span className="text-subtle-foreground">No coverage written</span>
                    )}
                  </Row>
                  <Row label="Referred by">
                    {s.referrer ?? <span className="text-subtle-foreground">Not stated</span>}
                  </Row>
                </dl>
              </section>
            ))}
          </div>
          <p className="text-muted-foreground mt-4 flex items-start gap-2 text-xs">
            <ShieldCheck className="mt-px size-3.5 shrink-0" aria-hidden />
            {edits > 0
              ? `${edits} ${edits === 1 ? 'value was' : 'values were'} corrected by you and will be written as corrected. `
              : ''}
            The write is idempotent: if the connection drops, retrying never creates duplicates.
          </p>
        </DialogBody>
        <DialogFooter>
          <Button variant="ghost" onClick={() => onOpenChange(false)} disabled={busy}>
            Cancel
          </Button>
          <Button variant="primary" onClick={onConfirm} disabled={busy}>
            {busy ? (
              <LoaderCircle className="animate-spin" aria-hidden />
            ) : (
              <FileCheck2 aria-hidden />
            )}
            {busy ? 'Approving' : 'Approve and write'}
          </Button>
        </DialogFooter>
      </DialogContent>
    </Dialog>
  );
}

export function RejectDialog({
  open,
  onOpenChange,
  busy,
  problems,
  onConfirm,
}: {
  open: boolean;
  onOpenChange: (open: boolean) => void;
  busy: boolean;
  problems: string[];
  onConfirm: (reason: string) => void;
}) {
  const [reason, setReason] = useState('');
  return (
    <Dialog open={open} onOpenChange={onOpenChange}>
      <DialogContent
        title="Reject this referral"
        description="Nothing is written to the EHR. The reason is recorded in the audit trail."
      >
        <DialogBody>
          <Problems lines={problems} />
          <RadioCards
            label="Reason for rejecting"
            value={reason}
            onChange={setReason}
            options={REJECT_REASONS.map(([value, label]) => ({
              value,
              label,
              hint: REJECT_HINTS[value],
            }))}
          />
        </DialogBody>
        <DialogFooter>
          <Button variant="ghost" onClick={() => onOpenChange(false)} disabled={busy}>
            Cancel
          </Button>
          <Button variant="danger" disabled={busy || !reason} onClick={() => onConfirm(reason)}>
            {busy ? <LoaderCircle className="animate-spin" aria-hidden /> : null}
            Reject referral
          </Button>
        </DialogFooter>
      </DialogContent>
    </Dialog>
  );
}

export function ReassignDialog({
  open,
  onOpenChange,
  staff,
  me,
  current,
  busy,
  onConfirm,
}: {
  open: boolean;
  onOpenChange: (open: boolean) => void;
  staff: string[];
  me: string;
  current: string | null;
  busy: boolean;
  onConfirm: (assignee: string | null) => void;
}) {
  const [choice, setChoice] = useState<string>(current ?? '__release');
  return (
    <Dialog open={open} onOpenChange={onOpenChange}>
      <DialogContent
        title="Assign this document"
        description="Only the assignee can edit and decide it."
      >
        <DialogBody>
          <RadioCards
            label="Assignee"
            value={choice}
            onChange={setChoice}
            options={[
              {
                value: '__release',
                label: 'Nobody: release to the queue',
                hint: 'Any reviewer can claim it.',
              },
              ...staff.map((s) => ({
                value: s,
                label: (
                  <span className="flex items-center gap-2">
                    <span
                      className="bg-surface-sunken flex size-6 items-center justify-center rounded-full text-[10px] font-semibold"
                      aria-hidden
                    >
                      {initials(s)}
                    </span>
                    <span className="font-mono text-xs">{s}</span>
                    {s === me ? <Badge tone="primary">You</Badge> : null}
                    {s === current ? <Badge>Current</Badge> : null}
                  </span>
                ),
              })),
            ]}
          />
        </DialogBody>
        <DialogFooter>
          <Button variant="ghost" onClick={() => onOpenChange(false)} disabled={busy}>
            Cancel
          </Button>
          <Button
            variant="primary"
            disabled={busy}
            onClick={() => onConfirm(choice === '__release' ? null : choice)}
          >
            Save assignment
          </Button>
        </DialogFooter>
      </DialogContent>
    </Dialog>
  );
}
