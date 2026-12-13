variable "region" {
  description = "AWS region for the demo VM."
  type        = string
  default     = "us-east-1"
}

variable "name" {
  description = "Name prefix for every resource."
  type        = string
  default     = "faxfhir-demo"
}

variable "instance_type" {
  description = "2 vCPU and 8 GB RAM is the documented minimum (docs/DEPLOY.md)."
  type        = string
  default     = "t3.large"
}

variable "disk_gb" {
  description = "Root volume size. Medplum, two Postgres instances and the image builds need about 40 GB."
  type        = number
  default     = 40

  validation {
    condition     = var.disk_gb >= 30
    error_message = "Use at least 30 GB: the image builds alone need about 20 GB."
  }
}

variable "ssh_public_key" {
  description = "Public key for the ubuntu user (contents of a .pub file)."
  type        = string
}

variable "ssh_cidr" {
  description = "The only network allowed to reach port 22, for example your IP as 203.0.113.7/32."
  type        = string

  validation {
    condition     = can(cidrhost(var.ssh_cidr, 0)) && var.ssh_cidr != "0.0.0.0/0"
    error_message = "Give a CIDR that is not the whole internet, for example 203.0.113.7/32."
  }
}

variable "git_url" {
  description = "Repository cloned onto the VM."
  type        = string
  default     = "https://github.com/hamzakamran01/fax-to-fhir.git"
}

variable "git_ref" {
  description = "Branch or tag checked out on the VM."
  type        = string
  default     = "main"
}

variable "domain" {
  description = "Demo domain. The app is served at app.<domain>, Medplum at fhir.<domain> and ehr.<domain>."
  type        = string
}

variable "route53_zone_id" {
  description = "Hosted zone for the domain. Empty: create the three A records yourself (output dns_records)."
  type        = string
  default     = ""
}
