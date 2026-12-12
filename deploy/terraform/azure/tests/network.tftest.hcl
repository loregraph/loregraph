mock_provider "azurerm" {}
override_module { target = module.host }

variables {
  ssh_cidr            = "192.0.2.8/32"
  ssh_public_key_file = "../tests/agent.pub"
}

run "public_web_and_restricted_ssh" {
  command = plan
  assert {
    condition = length(azurerm_network_security_group.app.security_rule) == 2 && alltrue([
      for rule in azurerm_network_security_group.app.security_rule :
      rule.direction == "Inbound" && rule.protocol == "Tcp" && rule.access == "Allow" &&
      (rule.name == "ssh" ?
        rule.source_address_prefix == var.ssh_cidr && toset(rule.destination_port_ranges) == toset(["22"]) :
      rule.source_address_prefix == "Internet" && toset(rule.destination_port_ranges) == toset(["80", "443"]))
    ])
    error_message = "Only HTTP and HTTPS should be public. Restrict SSH to the supplied CIDR."
  }
}
