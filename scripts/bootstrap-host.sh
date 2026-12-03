#!/usr/bin/env bash
# Host bootstrap for the demo VM (Ubuntu 24.04). Rerunnable. Runs ON the VM:
#   scripts/ssh.sh 'bash -s' < scripts/bootstrap-host.sh
# or, more usually, via:  make bootstrap
set -euo pipefail
export DEBIAN_FRONTEND=noninteractive
# Stop needrestart opening an interactive dialog mid-apt on 24.04.
echo '$nrconf{restart} = "a";' | sudo tee /etc/needrestart/conf.d/99-noprompt.conf >/dev/null 2>&1 || true

echo "### base packages"
sudo apt-get update -qq
# acl provides setfacl, used to give the container UID read access to the TLS key.
sudo apt-get install -y -qq ca-certificates curl gnupg unzip jq openssl acl

echo "### docker apt repo"
sudo install -m 0755 -d /etc/apt/keyrings
# Keep the key ARMORED as .asc. Dearmoring it breaks apt on 24.04 with
# NO_PUBKEY 7EA0A9C3F273FCD8, which looks like a mirror problem and is not.
sudo curl -fsSL https://download.docker.com/linux/ubuntu/gpg -o /etc/apt/keyrings/docker.asc
sudo chmod a+r /etc/apt/keyrings/docker.asc
grep -q 'BEGIN PGP PUBLIC KEY BLOCK' /etc/apt/keyrings/docker.asc \
  || { echo "docker gpg key looks wrong" >&2; exit 1; }
echo "deb [arch=$(dpkg --print-architecture) signed-by=/etc/apt/keyrings/docker.asc] https://download.docker.com/linux/ubuntu $(. /etc/os-release && echo "$VERSION_CODENAME") stable" \
  | sudo tee /etc/apt/sources.list.d/docker.list >/dev/null
sudo apt-get update -qq

echo "### docker engine, compose plugin, certbot + route53 plugin"
# python3-certbot-dns-route53 is what lets certbot answer the DNS-01 challenge.
# It picks up credentials from the instance role, so nothing is stored on disk.
sudo apt-get install -y -qq docker-ce docker-ce-cli containerd.io \
  docker-buildx-plugin docker-compose-plugin certbot python3-certbot-dns-route53
sudo usermod -aG docker "$USER"
sudo systemctl enable --now docker >/dev/null

echo "### install dir"
sudo mkdir -p /opt/wso2 && sudo chown "$USER:$USER" /opt/wso2
sudo mkdir -p /etc/letsencrypt/renewal-hooks/deploy

echo "### versions"
docker --version; sudo docker compose version; certbot --version 2>&1
setfacl --version | head -1; jq --version
echo -n "certbot route53 plugin: "; certbot plugins 2>/dev/null | grep -c dns-route53
echo "bootstrap complete"
