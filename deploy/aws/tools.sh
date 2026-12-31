#!/usr/bin/env bash
# Puts kubectl, Helm and Terraform into the folder $1, on GitHub's machine. Versions and checksums are
# those of deploy/tools.sh, and a test compares them.
set -euo pipefail

KUBECTL=1.37.4 HELM=4.3.3 TERRAFORM=1.17.3

mkdir -p "$1"
cd "$1"

fetch() { # CHECKSUM ADDRESS FILE
  curl --fail --silent --show-error --location --proto '=https' --retry 3 --output "$3" "$2"
  echo "$1  $3" | sha256sum --check --quiet
}

fetch dbb78632a3ce9f64c5dbe98bf4200d3063ef67f806745cdf95caf0e1497f4ca8 \
  "https://dl.k8s.io/release/v$KUBECTL/bin/linux/amd64/kubectl" kubectl
fetch 6cdf79e68da335e67f615c89c9ff090ff4733dbfef5ee8fd5f93ffbdd7460656 \
  "https://get.helm.sh/helm-v$HELM-linux-amd64.tar.gz" helm.tar.gz
fetch c020da3e2b9e6ab1484119034bfe4233aa2b1669fc10e2455edded020ccd0510 \
  "https://releases.hashicorp.com/terraform/$TERRAFORM/terraform_${TERRAFORM}_linux_amd64.zip" terraform.zip
tar -xzf helm.tar.gz --strip-components 1 linux-amd64/helm
unzip -qo terraform.zip terraform
chmod +x kubectl
rm helm.tar.gz terraform.zip
