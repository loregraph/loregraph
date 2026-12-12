terraform {
  required_version = ">= 1.7, < 2.0"
  required_providers {
    aws = {
      source  = "hashicorp/aws"
      version = "~> 6.75"
    }
  }
}

variable "region" {
  type    = string
  default = "us-east-1"
}

provider "aws" {
  region = var.region
}

data "aws_ssm_parameter" "ubuntu" {
  name = "/aws/service/canonical/ubuntu/server/24.04/stable/current/amd64/hvm/ebs-gp3/ami-id"
}

resource "aws_vpc" "app" {
  cidr_block = "10.42.0.0/24"
  tags       = { Name = var.name }
}

resource "aws_subnet" "app" {
  vpc_id     = aws_vpc.app.id
  cidr_block = aws_vpc.app.cidr_block
}

resource "aws_internet_gateway" "app" {
  vpc_id = aws_vpc.app.id
}

resource "aws_route_table" "app" {
  vpc_id = aws_vpc.app.id
  route {
    cidr_block = "0.0.0.0/0"
    gateway_id = aws_internet_gateway.app.id
  }
}

resource "aws_route_table_association" "app" {
  subnet_id      = aws_subnet.app.id
  route_table_id = aws_route_table.app.id
}

resource "aws_security_group" "app" {
  name   = var.name
  vpc_id = aws_vpc.app.id
  dynamic "ingress" {
    for_each = { "22" = var.ssh_cidr, "80" = "0.0.0.0/0", "443" = "0.0.0.0/0" }
    content {
      protocol    = "tcp"
      from_port   = tonumber(ingress.key)
      to_port     = tonumber(ingress.key)
      cidr_blocks = [ingress.value]
    }
  }
  egress {
    protocol    = "-1"
    from_port   = 0
    to_port     = 0
    cidr_blocks = ["0.0.0.0/0"]
  }
}

resource "aws_key_pair" "app" {
  key_name_prefix = "${var.name}-"
  public_key      = trimspace(file(pathexpand(var.ssh_public_key_file)))
}

resource "aws_instance" "app" {
  ami                    = data.aws_ssm_parameter.ubuntu.value
  instance_type          = "t3.large"
  subnet_id              = aws_subnet.app.id
  vpc_security_group_ids = [aws_security_group.app.id]
  key_name               = aws_key_pair.app.key_name
  metadata_options { http_tokens = "required" }
  root_block_device {
    volume_size = 40
    volume_type = "gp3"
    encrypted   = true
  }
  # A new Canonical image must not replace a VM holding an existing graph.
  lifecycle { ignore_changes = [ami] }
  tags = { Name = var.name }
}

resource "aws_eip" "app" {
  domain     = "vpc"
  instance   = aws_instance.app.id
  depends_on = [aws_internet_gateway.app]
}

module "host" {
  manages_vm  = true
  source      = "../host"
  docker_host = "ssh://ubuntu@${aws_eip.app.public_ip}"
  instance_id = aws_instance.app.id
  depends_on  = [aws_route_table_association.app]
}

output "docker_host" { value = "ssh://ubuntu@${aws_eip.app.public_ip}" }
output "public_ip" { value = aws_eip.app.public_ip }
