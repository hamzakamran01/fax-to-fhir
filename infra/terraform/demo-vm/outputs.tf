output "public_ip" {
  description = "Static IP of the demo VM."
  value       = aws_eip.demo.public_ip
}

output "ssh" {
  description = "SSH command for the next steps in docs/DEPLOY.md."
  value       = "ssh ubuntu@${aws_eip.demo.public_ip}"
}

output "dns_records" {
  description = "A records the demo needs (created here only when route53_zone_id is set)."
  value       = { for h in local.hosts : "${h}.${var.domain}" => aws_eip.demo.public_ip }
}

output "app_url" {
  description = "Review app, once demo-init has run."
  value       = "https://app.${var.domain}/"
}
