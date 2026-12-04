# Grand Meridian AI demo — operational entry points.
# Everything here is rerunnable; nothing is destructive except `destroy`,
# which asks you to type the deployment name first.

.PHONY: help infra bootstrap certs workspace thunderid gateway register mcp apps moesif-synth seed-identity theme-identity artifacts artifacts-dry all health \
        amp-infra amp-bootstrap amp-dry amp amp-mcp amp-ssh \
        start stop status logs ssh destroy

help:          ## show this help
	@grep -E '^[a-z-]+:.*?## ' $(MAKEFILE_LIST) | sed 's/:.*## /\t/' | expand -t22

# --- standing it up, in order ------------------------------------------------
infra:         ## create the AWS VPC, security group, Elastic IP and instance
	bash infra.sh
bootstrap:     ## install docker, compose and certbot on the instance
	scripts/ssh.sh 'bash -s' < scripts/bootstrap-host.sh
certs:         ## issue the Let's Encrypt certificate and install the renewal hook
	bash scripts/issue-certs.sh
workspace:     ## deploy the AI Workspace, Platform API and API Portal
	bash scripts/deploy-workspace.sh
thunderid:     ## deploy ThunderID (the identity provider) - before the gateway
	bash scripts/deploy-thunderid.sh
gateway:       ## deploy the AI Gateway
	bash scripts/deploy-gateway.sh
register:      ## register the gateway with the control plane (single-use token)
	bash scripts/register-gateway.sh

# --- demo content ------------------------------------------------------------
mcp:           ## build and start the four Meridian MCP servers on the VM
	bash scripts/deploy-mcp.sh
apps:          ## build and start the three sample apps on the VM (ports 8445 to 8447)
	bash scripts/deploy-apps.sh
moesif-synth:  ## install the synthetic Moesif traffic job on the VM (every 15 minutes)
	bash scripts/deploy-moesif-synth.sh
seed-identity: ## create the demo users and roles in ThunderID
	bash scripts/seed-thunderid.sh
theme-identity: ## give ThunderID's sign-in page the Meridian look
	bash scripts/theme-thunderid.sh
artifacts:     ## apply demo/artifacts/ to the control plane and deploy them
	bash scripts/apply-artifacts.sh
artifacts-dry: ## show what applying the artifacts would change
	bash scripts/apply-artifacts.sh --dry-run

all: infra bootstrap certs workspace thunderid gateway   ## everything except register

# --- agent manager (its own VM) ----------------------------------------------
amp-infra:     ## create the Agent Manager VM, Elastic IP, DNS records and DNS-01 IAM user
	bash agent-manager/infra.sh
amp-bootstrap: ## install docker, k3d, kubectl and helm on the Agent Manager VM
	bash -c 'source ./env.sh && source ./versions.env && SSH_TARGET=amp scripts/ssh.sh \
	  "AMP_KUBECTL_VERSION=$$AMP_KUBECTL_VERSION AMP_K3D_VERSION=$$AMP_K3D_VERSION AMP_K3D_SHA256=$$AMP_K3D_SHA256 AMP_HELM_VERSION=$$AMP_HELM_VERSION bash -s" < agent-manager/bootstrap-host.sh'
amp-dry:       ## resolve the Agent Manager version and render what would be installed
	bash agent-manager/deploy.sh dry-run
amp:           ## install Agent Manager (15 to 20 minutes)
	bash agent-manager/deploy.sh install
amp-mcp:       ## run the Concierge and Reservations MCP servers on the Agent Manager VM
	bash agent-manager/deploy-mcp.sh
amp-ssh:       ## open a shell on the Agent Manager VM
	SSH_TARGET=amp scripts/ssh.sh

# --- day to day --------------------------------------------------------------
health:        ## is the demo working right now? run this before a meeting
	bash scripts/health.sh
status:        ## instance state
	bash scripts/power.sh status
start:         ## start the instance
	bash scripts/power.sh start
stop:          ## stop the instance (keeps the Elastic IP and the disk)
	bash scripts/power.sh stop
ssh:           ## open a shell on the instance
	scripts/ssh.sh
logs:          ## tail the gateway controller log
	bash -c 'source ./env.sh && source ./versions.env && \
	  scripts/ssh.sh "cd $$GW_DIR && docker compose logs --tail 80 gateway-controller"'

destroy:       ## delete all AWS resources (asks for confirmation)
	bash scripts/destroy.sh
