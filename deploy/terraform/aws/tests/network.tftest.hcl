mock_provider "aws" {}
override_module { target = module.host }

variables {
  ssh_cidr            = "192.0.2.8/32"
  ssh_public_key_file = "../tests/agent.pub"
}

run "public_web_and_restricted_ssh" {
  command = plan
  assert {
    condition = alltrue([
      for rule in aws_security_group.app.ingress :
      rule.protocol == "tcp" && rule.from_port == rule.to_port &&
      rule.cidr_blocks == tolist([rule.from_port == 22 ? var.ssh_cidr : "0.0.0.0/0"])
    ]) && toset([for rule in aws_security_group.app.ingress : rule.from_port]) == toset([22, 80, 443])
    error_message = "Only HTTP and HTTPS should be public. Restrict SSH to the supplied CIDR."
  }
}

run "reject_open_ssh" {
  command = plan
  variables { ssh_cidr = "0.0.0.0/0" }
  expect_failures = [var.ssh_cidr]
}
