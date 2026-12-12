variable "name" {
  description = "Name for this deployment's cloud resources."
  type        = string
  default     = "loregraph"
}
variable "ssh_public_key_file" {
  description = "Path on the operator's machine to the SSH public key for the VM."
  type        = string
  default     = "~/.ssh/id_ed25519.pub"
}
variable "ssh_cidr" {
  description = "IPv4 CIDR allowed to reach SSH, usually the agent's public address with /32."
  type        = string
  validation {
    condition     = can(cidrnetmask(var.ssh_cidr)) && !endswith(var.ssh_cidr, "/0")
    error_message = "Supply an IPv4 network restricted to your SSH clients."
  }
}
