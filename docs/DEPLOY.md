# Deploying the public demo

One small Linux VM runs the whole stack behind Caddy, with automatic HTTPS. Synthetic data only: never point a fax line, a real EHR or real patient data at it. Design and trade-offs: [ADR 0017](adr/0017-public-demo-deploy.md).

## What you need

| Item             | Notes                                                                                                                                               |
| ---------------- | --------------------------------------------------------------------------------------------------------------------------------------------------- |
| A Linux VM       | Ubuntu 24.04 LTS, 2 vCPU, 8 GB RAM, 40 GB disk (Medplum, two Postgres instances, Tesseract and the Next.js build). AWS `t3.large` or an equivalent. |
| Firewall         | Inbound 22 (your IP only), 80 and 443. Nothing else.                                                                                                |
| A domain         | Three DNS A records to the VM: `app.<domain>`, `fhir.<domain>`, `ehr.<domain>`.                                                                     |
| An email         | For the Let's Encrypt account.                                                                                                                      |
| `OPENAI_API_KEY` | Optional. Without it the worker drafts with the offline rules baseline (ADR 0023).                                                                  |

## First deploy

On AWS, [infra/terraform/demo-vm](../infra/terraform/demo-vm/README.md) creates the VM, firewall, static IP and DNS records and prepares the host (Docker, git, just, the clone); then continue at step 3 below.

On the VM, as a normal user in the `docker` group:

```sh
# 1. Docker Engine with the compose plugin, git and just
curl -fsSL https://get.docker.com | sh
sudo usermod -aG docker "$USER" && newgrp docker
sudo apt-get install -y git just   # or: curl -LsSf https://just.systems/install.sh | bash -s -- --to ~/.local/bin

# 2. The code
git clone https://github.com/hamzakamran01/fax-to-fhir.git && cd fax-to-fhir

# 3. Configuration with fresh secrets (prints the shared demo sign-in once)
python3 infra/scripts/demo_env.py --domain demo.example.org --email ops@example.org

# 4. Optional: live extraction
#    add to infra/.env: FAXFHIR_LLM_PROVIDER=openai, OPENAI_API_KEY=..., FAXFHIR_OPENAI_MODEL=...

# 5. Build, configure Medplum, create demo staff, then open ports 80 and 443
just demo-init
```

`demo-init` keeps every port closed until Medplum's default admin password is gone, sign-in is configured for `https://app.<domain>/` and self-registration is off. Caddy starts last and fetches certificates on first request.

Open `https://app.<domain>/` and sign in as `demo.coordinator@example.com` or `demo.supervisor@example.com` with the password `demo_env.py` printed (also in `infra/.env` as `FAXFHIR_DEMO_PASSWORD`).

## Synthetic faxes

Copy the sample faxes (`samples/faxes/*.pdf`) or a few generated documents (`just data-build` on a workstation; files under `data/docs/42/`) to the VM's `data/demo/`, then:

```sh
just demo-seed     # sends every PDF and TIFF in data/demo/ through the signed fax webhook
```

Sending the same file again is deduplicated by its SHA-256.

## Operating it

| Task                       | Command                                                                                                         |
| -------------------------- | --------------------------------------------------------------------------------------------------------------- |
| Status                     | `just demo-ps`                                                                                                  |
| Logs of one service        | `docker compose -f infra/docker-compose.yml -f infra/docker-compose.demo.yml --env-file infra/.env logs -f api` |
| Update to a new version    | `git pull && just demo-init` (rebuilds; Caddy is down for about a minute)                                       |
| Stop, keep data            | `just demo-down`                                                                                                |
| Reset to an empty demo     | `just demo-down`, then `docker volume ls` and remove the `faxfhir_*` volumes, then `just demo-init`             |
| Kill switch for EHR writes | Write operations page in the app (supervisor), or `PUT /v1/writes/paused`                                       |

Recovery procedures (failed writes, dead letters, backups, secret rotation) are in [RUNBOOK.md](RUNBOOK.md).

## Checks after a deploy

- `https://app.<domain>/` redirects to Medplum's sign-in at `https://ehr.<domain>/` and back.
- `curl -sI http://app.<domain>/` answers 308 to https; responses carry `Strict-Transport-Security`.
- Medplum's default `admin@example.com` / `medplum_admin` sign-in is refused; `https://ehr.<domain>/register` refuses new accounts.
- `docker compose ... ps` shows every service healthy; only Caddy publishes 80 and 443 on `0.0.0.0`.

## What this deploy is not

Not production and not for PHI. There is no BAA, no backup schedule, no high availability and one shared demo account per role. The production path (managed Postgres, S3 with KMS, a secrets manager, a BAA with every vendor) is outlined in [SECURITY.md](SECURITY.md) (encryption and secrets sections).
