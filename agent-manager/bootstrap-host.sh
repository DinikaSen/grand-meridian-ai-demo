#!/usr/bin/env bash
# Host bootstrap for the Agent Manager VM (Ubuntu 24.04). Rerunnable. Runs ON
# the VM, with the AMP_* tool versions from versions.env in the environment:
#   make amp-bootstrap
#
# The Agent Manager installer does not install host tooling; it checks for
# docker, k3d, kubectl, helm, curl and lsof and stops if any is missing.
set -euo pipefail
export DEBIAN_FRONTEND=noninteractive
: "${AMP_KUBECTL_VERSION:?}" "${AMP_K3D_VERSION:?}" "${AMP_K3D_SHA256:?}" "${AMP_HELM_VERSION:?}"
echo '$nrconf{restart} = "a";' | sudo tee /etc/needrestart/conf.d/99-noprompt.conf >/dev/null 2>&1 || true

echo "### base packages"
sudo apt-get update -qq
sudo apt-get install -y -qq ca-certificates curl gnupg jq openssl lsof tar

echo "### docker"
sudo install -m 0755 -d /etc/apt/keyrings
sudo curl -fsSL https://download.docker.com/linux/ubuntu/gpg -o /etc/apt/keyrings/docker.asc
sudo chmod a+r /etc/apt/keyrings/docker.asc
echo "deb [arch=$(dpkg --print-architecture) signed-by=/etc/apt/keyrings/docker.asc] https://download.docker.com/linux/ubuntu $(. /etc/os-release && echo "$VERSION_CODENAME") stable" \
  | sudo tee /etc/apt/sources.list.d/docker.list >/dev/null
sudo apt-get update -qq
sudo apt-get install -y -qq docker-ce docker-ce-cli containerd.io docker-buildx-plugin
sudo usermod -aG docker "$USER"
sudo systemctl enable --now docker >/dev/null

T=$(mktemp -d); trap 'rm -rf "$T"' EXIT; cd "$T"

echo "### kubectl $AMP_KUBECTL_VERSION"
curl -fsSLO "https://dl.k8s.io/release/$AMP_KUBECTL_VERSION/bin/linux/amd64/kubectl"
curl -fsSLO "https://dl.k8s.io/release/$AMP_KUBECTL_VERSION/bin/linux/amd64/kubectl.sha256"
echo "$(cat kubectl.sha256)  kubectl" | sha256sum -c - >/dev/null
sudo install -m 0755 kubectl /usr/local/bin/kubectl

echo "### k3d $AMP_K3D_VERSION"
curl -fsSL -o k3d "https://github.com/k3d-io/k3d/releases/download/$AMP_K3D_VERSION/k3d-linux-amd64"
echo "$AMP_K3D_SHA256  k3d" | sha256sum -c - >/dev/null
sudo install -m 0755 k3d /usr/local/bin/k3d

echo "### helm $AMP_HELM_VERSION"
curl -fsSLO "https://get.helm.sh/helm-$AMP_HELM_VERSION-linux-amd64.tar.gz"
curl -fsSL "https://get.helm.sh/helm-$AMP_HELM_VERSION-linux-amd64.tar.gz.sha256sum" | sha256sum -c - >/dev/null
tar xzf "helm-$AMP_HELM_VERSION-linux-amd64.tar.gz"
sudo install -m 0755 linux-amd64/helm /usr/local/bin/helm

sudo mkdir -p /opt/amp && sudo chmod 700 /opt/amp

echo "### versions"
docker --version; kubectl version --client 2>/dev/null | head -1; k3d version | head -1; helm version --short
echo "bootstrap complete"
