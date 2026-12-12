# ADR 0022: Patient confirmation by SMS, staff-approved and sent at most once

- Status: accepted
- Date: 2026-12-10
- Deciders: Hamza Kamran

## Context

PRD F19 (P2): confirm approved referrals with the patient by SMS or voice, using Twilio test credentials. Every other external effect in FaxToFHIR is a FHIR write, made safe to repeat with conditional creates and an idempotency key, and retried until it lands. A text message is different in three ways:

- it cannot be recalled, and a duplicate reaches a person, not a server;
- Twilio's Messages API takes no idempotency key, so a resend after a lost response is a second text;
- SMS is not a secure channel, and the number on a fax may belong to someone else.

## Decision

- **Staff approve every text.** Only a referral a person already approved qualifies, and the number comes from that approval snapshot, never from a model draft. A coordinator or supervisor (`patient:confirm`) approves the text in the Confirm tab, under an idempotency key.
- **Minimum necessary content.** The template names the clinic and a callback number and asks for YES. No patient name, date of birth, specialty or diagnosis (`TEMPLATE_VERSION` 1).
- **At most once.** The `patient_confirmations` outbox is drained by a relay that commits `sending` before calling the provider. Only a failure that provably never reached the provider (connection refused, DNS) is retried. A 4xx is `failed`. A timeout, 429, 5xx, an unexpected exception, or a lease that expires mid-send is `unknown`: the app asks a person to check the provider console and record whether it was delivered. The system never resends on its own.
- **Opt-out is sticky.** Replies are classified by their first word (stop words win; then NO or WRONG; then YES). A STOP blocks that number on every later referral. Reply text is not stored or logged, only its class.
- **Signed webhook.** `POST /v1/sms/twilio/inbound` verifies `X-Twilio-Signature` (HMAC-SHA1 over the configured public URL and the sorted form fields, constant-time compare) and is closed unless both the URL and the token are set.
- **Providers.** `simulated` is the default in Compose: nothing leaves the machine and the app labels such messages Simulated. The Twilio adapter is built and tested against recorded HTTP exchanges; it has not been run against a Twilio account from this repository.
- **Voice is out of scope** for now: the same outbox and protocol would carry a call, but SMS covers the confirmation use case with less to verify.

## Alternatives considered

- **At least once with a dedupe window** (skip a resend if one was sent in the last N minutes): still double-texts when the first send's outcome is unknown, which is exactly the case that matters.
- **Automatic texts on approval**: saves a click but texts numbers nobody looked at; the approval screen shows the masked number and the exact message first.
- **Patient name in the message**: friendlier, but discloses a referral to whoever holds the number.

## Consequences

- Some confirmations need a person to resolve an unknown send. The runbook covers it, and the Confirm tab shows the action inline.
- Delivery status callbacks (delivered, undelivered) are not consumed yet; the state reflects what the API call returned plus the reply.
- `confirmation.*` audit events carry ids and outcome codes only.
