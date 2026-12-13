# One small VM for the public demo (ADR 0017, docs/DEPLOY.md). Synthetic data only.
#
# Terraform creates the machine, its firewall, a static IP and, optionally, the
# three DNS records. Cloud-init installs Docker, git and just and clones the
# repository. Secrets are not created here: run infra/scripts/demo_env.py and
# `just demo-init` on the VM, so no secret ends up in Terraform state or in the
# cloud-init logs.

data "aws_ami" "ubuntu" {
  most_recent = true
  owners      = ["099720109477"] # Canonical

  filter {
    name   = "name"
    values = ["ubuntu/images/hvm-ssd-gp3/ubuntu-noble-24.04-amd64-server-*"]
  }

  filter {
    name   = "virtualization-type"
    values = ["hvm"]
  }
}

data "aws_vpc" "default" {
  default = true
}

resource "aws_key_pair" "demo" {
  key_name   = var.name
  public_key = var.ssh_public_key
}

resource "aws_security_group" "demo" {
  name        = var.name
  description = "FaxToFHIR demo: SSH from one network, HTTP and HTTPS for Caddy"
  vpc_id      = data.aws_vpc.default.id
}

resource "aws_vpc_security_group_ingress_rule" "ssh" {
  security_group_id = aws_security_group.demo.id
  description       = "SSH from the operator only"
  cidr_ipv4         = var.ssh_cidr
  ip_protocol       = "tcp"
  from_port         = 22
  to_port           = 22
}

resource "aws_vpc_security_group_ingress_rule" "web" {
  for_each = toset(["80", "443"])

  security_group_id = aws_security_group.demo.id
  description       = "Caddy (HTTP for the ACME challenge and redirects, HTTPS)"
  cidr_ipv4         = "0.0.0.0/0"
  ip_protocol       = "tcp"
  from_port         = tonumber(each.value)
  to_port           = tonumber(each.value)
}

resource "aws_vpc_security_group_egress_rule" "all" {
  security_group_id = aws_security_group.demo.id
  description       = "Package registries, image pulls, Let's Encrypt, the model API"
  cidr_ipv4         = "0.0.0.0/0"
  ip_protocol       = "-1"
}

resource "aws_instance" "demo" {
  ami                    = data.aws_ami.ubuntu.id
  instance_type          = var.instance_type
  key_name               = aws_key_pair.demo.key_name
  vpc_security_group_ids = [aws_security_group.demo.id]

  user_data = templatefile("${path.module}/cloud-init.yaml.tftpl", {
    git_url = var.git_url
    git_ref = var.git_ref
  })
  user_data_replace_on_change = true

  metadata_options {
    http_tokens   = "required" # IMDSv2 only
    http_endpoint = "enabled"
  }

  root_block_device {
    volume_type           = "gp3"
    volume_size           = var.disk_gb
    encrypted             = true
    delete_on_termination = true
  }

  tags = {
    Name = var.name
  }
}

resource "aws_eip" "demo" {
  domain   = "vpc"
  instance = aws_instance.demo.id

  tags = {
    Name = var.name
  }
}

locals {
  hosts = ["app", "fhir", "ehr"]
}

resource "aws_route53_record" "demo" {
  for_each = var.route53_zone_id == "" ? toset([]) : toset(local.hosts)

  zone_id = var.route53_zone_id
  name    = "${each.value}.${var.domain}"
  type    = "A"
  ttl     = 300
  records = [aws_eip.demo.public_ip]
}
