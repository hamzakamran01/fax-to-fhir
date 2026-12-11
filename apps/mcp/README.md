# apps/mcp

MCP tool server (F14, [ADR 0019](../../docs/adr/0019-mcp-server.md)). Staff use it from any MCP client; every call runs as the signed-in staff member.

| Tool                   | Kind  | Needs              | Returns                                                                     |
| ---------------------- | ----- | ------------------ | --------------------------------------------------------------------------- |
| `list_review_queue`    | read  | `queue:view`       | queue items with SLA status and a review link                               |
| `get_referral_draft`   | read  | `document:review`  | field values, confidence, validation, missing items, match decision         |
| `search_patient`       | read  | `document:review`  | up to 10 patients: id, name, birth date, gender (family name plus one more) |
| `request_missing_info` | write | `outreach:request` | first call: letter and approval token; second call: the recorded request    |

No tool writes to the EHR. `request_missing_info` records a missing-information request (after the approval token and the person's confirmation); staff print and fax it from the review app, and the worker writes the CommunicationRequest.

## Run

`just up` starts it on `http://localhost:8010/mcp` (streamable HTTP). `just medplum-bootstrap` creates the `faxfhir-mcp` sign-in client and the approval key in `infra/.env.mcp`.

Connect an MCP client with:

- server URL `http://localhost:8010/mcp`
- OAuth client id: the `faxfhir-mcp` id printed by `just medplum-bootstrap` (dynamic registration is refused)
- redirect URI: the client's callback, registered with `FAXFHIR_MCP_REDIRECT_URI=<uri> just medplum-bootstrap` (default: the MCP Inspector's `http://localhost:6274/oauth/callback`)

Sign in as a staff member with a role (for example `just demo-staff`).

Local stdio, for development: `FAXFHIR_MCP_ACCESS_TOKEN=<staff token> uv run faxfhir-mcp --stdio`.

```bash
uv run pytest apps/mcp                                   # unit tests
uv run pytest apps/worker/tests/test_mcp_flow.py -m integration   # through the real API
```
