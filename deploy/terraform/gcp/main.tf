terraform {
  required_version = ">= 1.7, < 2.0"
  required_providers {
    google = {
      source  = "hashicorp/google"
      version = "~> 8.12"
    }
  }
}
variable "project" { type = string }
variable "zone" {
  type    = string
  default = "us-central1-a"
}
locals {
  region = replace(var.zone, "/-[a-z]$/", "")
}
provider "google" {
  project = var.project
  zone    = var.zone
  region  = local.region
}

resource "google_compute_network" "app" {
  name                    = var.name
  auto_create_subnetworks = false
}
resource "google_compute_subnetwork" "app" {
  name          = var.name
  network       = google_compute_network.app.id
  region        = local.region
  ip_cidr_range = "10.42.0.0/24"
}
resource "google_compute_firewall" "app" {
  for_each      = { ssh = [var.ssh_cidr], web = ["0.0.0.0/0"] }
  name          = "${var.name}-${each.key}"
  network       = google_compute_network.app.id
  target_tags   = [var.name]
  source_ranges = each.value
  allow {
    protocol = "tcp"
    ports    = each.key == "ssh" ? ["22"] : ["80", "443"]
  }
}
resource "google_compute_address" "app" {
  name   = var.name
  region = local.region
}
resource "google_compute_instance" "app" {
  name         = var.name
  machine_type = "e2-standard-2"
  zone         = var.zone
  tags         = [var.name]
  boot_disk {
    initialize_params {
      image = "ubuntu-os-cloud/ubuntu-2404-lts-amd64"
      size  = 40
      type  = "pd-balanced"
    }
  }
  network_interface {
    subnetwork = google_compute_subnetwork.app.id
    access_config { nat_ip = google_compute_address.app.address }
  }
  metadata = {
    block-project-ssh-keys = "TRUE"
    enable-oslogin         = "FALSE"
    ssh-keys               = "lgadmin:${trimspace(file(pathexpand(var.ssh_public_key_file)))}"
  }
}
module "host" {
  manages_vm  = true
  source      = "../host"
  docker_host = "ssh://lgadmin@${google_compute_address.app.address}"
  instance_id = google_compute_instance.app.instance_id
  depends_on  = [google_compute_firewall.app]
}
output "docker_host" { value = "ssh://lgadmin@${google_compute_address.app.address}" }
output "public_ip" { value = google_compute_address.app.address }
