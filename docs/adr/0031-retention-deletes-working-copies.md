# ADR 0031: Retention deletes working copies and keeps the proof

- Status: accepted
- Date: 2026-12-21
- Deciders: Hamza Kamran

## Context

SECURITY.md described configurable retention with a 30-day default. No code did it: nothing was ever deleted, and the storage adapter could not delete (audit finding F2). Every page image, OCR text and extracted value stayed forever.

## Decision

The worker sweeps once an hour when it has nothing else to do.

- A document is due when it is `WRITTEN` or `REJECTED`, was last changed more than `FAXFHIR_RETENTION_DAYS` ago, and has no write, letter or SMS still waiting.
- Deleted: page images, thumbnails, OCR text, page rows, extractions, match candidates, reviewer edits, payer determinations, and the content of approval snapshots, letters and SMS rows, phone number included.
- Kept: the document row (id, hash, states, times), FHIR ids, counts, stage runs and the audit chain. The purge itself is an audit event.
- The original follows the same rule for a rejected fax. For a written one the EHR links to it ([ADR 0015](0015-exactly-once-write-original-in-own-store.md)), so it goes only when `FAXFHIR_RETENTION_ORIGINAL_DAYS` is set.
- A number that opted out of SMS is kept. It must never be texted again.
- It is off by default. Deleting cannot be undone, so a person has to choose the number.

Files go before rows. If the worker dies in between, the next sweep finds the document again and finishes, because deleting a missing file is not an error. Page files are named by their content and two faxes can share one: it stays while another fax uses it, and an advisory lock keeps the sweep from deleting a file that a new fax is about to reuse.

## Consequences

- Measured in tests against Postgres: after a purge no table holds the patient name, member ID, phone or reason of that fax.
- A payer answer that arrives after the purge cannot be linked to its referral here any more. Choose the days with that in mind.
- A late SMS reply finds no message to attach to and is dropped. The carrier or provider must honour a late STOP.
- The edit rate on the operations page covers only documents that still have their values.
- Unfinished documents (`DEAD_LETTER`, `WRITE_FAILED`, review queue) are never deleted. Somebody has to finish them.
- Not covered: database backups, bucket versions, exported logs and the copy in the EHR. They need their own expiry.
