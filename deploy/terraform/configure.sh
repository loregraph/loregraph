#!/bin/sh
# Create the private Compose settings beside the selected Terraform root.
set -eu
root=${1:?Usage: configure.sh TERRAFORM_DIRECTORY [--secrets-manager]}
shift
exec sh "$(dirname "$0")/../configure.sh" "$root/host.env" "$@"
