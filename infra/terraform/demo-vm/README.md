# Terraform: demo VM on AWS

Creates the single VM the public demo runs on ([docs/DEPLOY.md](../../../docs/DEPLOY.md), [ADR 0017](../../../docs/adr/0017-public-demo-deploy.md)). Synthetic data only.

| Resource       | Detail                                                                        |
| -------------- | ----------------------------------------------------------------------------- |
| EC2 instance   | Ubuntu 24.04, `t3.large`, 40 GB encrypted gp3, IMDSv2 only                    |
| Security group | 22 from `ssh_cidr` only (the whole internet is refused), 80 and 443 for Caddy |
| Elastic IP     | Stable address for the DNS records                                            |
| Route 53       | `app.`, `fhir.`, `ehr.` A records, only when `route53_zone_id` is set         |
| Cloud-init     | Docker with compose, git, just; clones the repository. No secrets             |

Secrets are not created by Terraform: they would end up in the state file and the cloud-init log. After `apply`, follow DEPLOY.md from step 3 over SSH (`demo_env.py`, then `just demo-init`).

```bash
cp terraform.tfvars.example terraform.tfvars   # gitignored
terraform init
terraform plan
terraform apply
```

Outputs: `public_ip`, `ssh`, `dns_records` (create them yourself without Route 53) and `app_url`. `terraform destroy` removes everything, including the disk and its data.

Status: written and checked with `terraform validate` (AWS provider 6.75). It has not been applied: running it needs an AWS account, and it costs money while the VM exists.
