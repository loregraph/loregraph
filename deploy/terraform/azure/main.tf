terraform {
  required_version = ">= 1.7, < 2.0"
  required_providers {
    azurerm = {
      source  = "hashicorp/azurerm"
      version = "~> 5.16"
    }
  }
}
variable "location" {
  type    = string
  default = "eastus2"
}
provider "azurerm" {
  features {}
}
resource "azurerm_resource_group" "app" {
  name     = var.name
  location = var.location
}
resource "azurerm_virtual_network" "app" {
  name                = var.name
  location            = var.location
  resource_group_name = azurerm_resource_group.app.name
  address_space       = ["10.42.0.0/24"]
}
resource "azurerm_subnet" "app" {
  name                 = var.name
  resource_group_name  = azurerm_resource_group.app.name
  virtual_network_name = azurerm_virtual_network.app.name
  address_prefixes     = ["10.42.0.0/24"]
}
resource "azurerm_network_security_group" "app" {
  name                = var.name
  location            = var.location
  resource_group_name = azurerm_resource_group.app.name
  dynamic "security_rule" {
    for_each = { ssh = 100, web = 110 }
    content {
      name                       = security_rule.key
      priority                   = security_rule.value
      direction                  = "Inbound"
      access                     = "Allow"
      protocol                   = "Tcp"
      source_port_range          = "*"
      destination_port_ranges    = security_rule.key == "ssh" ? ["22"] : ["80", "443"]
      source_address_prefix      = security_rule.key == "ssh" ? var.ssh_cidr : "Internet"
      destination_address_prefix = "*"
    }
  }
}
resource "azurerm_public_ip" "app" {
  name                = var.name
  location            = var.location
  resource_group_name = azurerm_resource_group.app.name
  allocation_method   = "Static"
  sku                 = "Standard"
}
resource "azurerm_network_interface" "app" {
  name                = var.name
  location            = var.location
  resource_group_name = azurerm_resource_group.app.name
  ip_configuration {
    name                          = "primary"
    subnet_id                     = azurerm_subnet.app.id
    private_ip_address_allocation = "Dynamic"
    public_ip_address_id          = azurerm_public_ip.app.id
  }
}
resource "azurerm_network_interface_security_group_association" "app" {
  network_interface_id      = azurerm_network_interface.app.id
  network_security_group_id = azurerm_network_security_group.app.id
}
resource "azurerm_linux_virtual_machine" "app" {
  name                            = var.name
  location                        = var.location
  resource_group_name             = azurerm_resource_group.app.name
  size                            = "Standard_D2s_v5"
  admin_username                  = "lgadmin"
  disable_password_authentication = true
  network_interface_ids           = [azurerm_network_interface.app.id]
  admin_ssh_key {
    username   = "lgadmin"
    public_key = trimspace(file(pathexpand(var.ssh_public_key_file)))
  }
  os_disk {
    caching              = "ReadWrite"
    storage_account_type = "StandardSSD_LRS"
    disk_size_gb         = 40
  }
  source_image_reference {
    publisher = "Canonical"
    offer     = "ubuntu-24_04-lts"
    sku       = "server"
    version   = "latest"
  }
}
module "host" {
  manages_vm  = true
  source      = "../host"
  docker_host = "ssh://lgadmin@${azurerm_public_ip.app.ip_address}"
  instance_id = azurerm_linux_virtual_machine.app.virtual_machine_id
  depends_on  = [azurerm_network_interface_security_group_association.app]
}
output "docker_host" { value = "ssh://lgadmin@${azurerm_public_ip.app.ip_address}" }
output "public_ip" { value = azurerm_public_ip.app.ip_address }
