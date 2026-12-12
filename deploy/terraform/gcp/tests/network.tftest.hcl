mock_provider "google" {}
override_module { target = module.host }

variables {
  project             = "loregraph-test"
  ssh_cidr            = "192.0.2.8/32"
  ssh_public_key_file = "../tests/agent.pub"
}

run "public_web_and_restricted_ssh" {
  command = plan
  assert {
    condition = (
      google_compute_firewall.app["ssh"].source_ranges == toset([var.ssh_cidr]) &&
      toset(one(google_compute_firewall.app["ssh"].allow).ports) == toset(["22"]) &&
      google_compute_firewall.app["web"].source_ranges == toset(["0.0.0.0/0"]) &&
      toset(one(google_compute_firewall.app["web"].allow).ports) == toset(["80", "443"])
    )
    error_message = "Only HTTP and HTTPS should be public. Restrict SSH to the supplied CIDR."
  }
}
