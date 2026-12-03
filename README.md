# Grand Meridian AI demo

A reproducible WSO2 AI Platform demonstration: AI Workspace, API Portal, an AI
Gateway on the STS release line and ThunderID as the identity provider, all on
a single AWS instance with Docker Compose.

It is built to be **stood up on demand rather than kept alive**. Everything is
in this repository, so the answer to a demo environment that has drifted,
filled up with someone else's test data, or simply broken is to destroy it and
run `make all` again — not to repair it.

```
make infra        create the VPC, security group, Elastic IP and instance
make bootstrap    install docker, compose and certbot
make certs        issue the Let's Encrypt certificate
make workspace    deploy AI Workspace + Platform API + API Portal
make thunderid    deploy ThunderID (the identity provider)
make gateway      deploy the AI Gateway
make register     register the gateway with the control plane
```

`make all` runs everything except `register`, which is separate because it
consumes a single-use token.

Before a demo: **`make health`**. It verifies DNS, TLS, certificate expiry,
every endpoint and the control-plane connection, and tells you which one is
broken. It is read-only and takes a few seconds.

## What runs where

Four hostnames on one certificate, one per component, so each reads clearly
during a demo and any one of them could later move to its own host without a
rename.

| | Port | Purpose |
|---|---|---|
| `<demo>-mcp-hub` | 9543 | API Portal — the developer-facing catalogue |
| `<demo>-ai-workspace` | 9643 | AI Workspace (Platform API on 9243, not public) |
| `<demo>-ai-gateway` | 8443 | AI Gateway — the traffic endpoint |
| `<demo>-thunderid` | 8090 | ThunderID — identity |

All four share the deployment prefix, so one zone can hold several of these
deployments side by side. Change `DEMO` and every hostname, AWS resource and
Compose project name moves with it.

## Prerequisites

- An AWS account and the AWS CLI, authenticated, with permission to create
  VPCs, EC2 instances and Secrets Manager entries.
- A Route 53 hosted zone. `infra.sh` creates the four A records itself.
- Credentials for `registry.wso2.com` — the STS gateway images are not public.
- The two distribution packs (see below).

## Setup

```bash
cp env.sh.example env.sh      # then edit: region, hostnames, ACME email
```

`env.sh` is gitignored. Nothing secret belongs in it — it holds names and
hostnames only.

### Distribution packs

The zips are not committed; they are hundreds of megabytes and are not ours to
redistribute. Put them in `packs/`:

```
packs/wso2apip-ai-workspace-1.0.0.zip
packs/wso2apip-ai-gateway-stsrelease-2026.10.0.zip
```

Only their `docker-compose.yaml`, `setup.sh` and `resources/` are actually
used — the container images come from the registry, pinned by digest in
`versions.env`.

### Secrets

Secrets live in AWS Secrets Manager under `$SECRET_PREFIX/`, never in this
repository. Create these before deploying:

| Secret | What it is |
|---|---|
| `registry-username`, `registry-password` | `registry.wso2.com` pull credentials |
| `moesif-application-id` | analytics collector id |
| `openai-api-key` | *optional* — embeddings for semantic-cache / semantic-prompt-guard only. Not needed unless you use those policies, and **not** the LLM provider credential, which is configured in AI Workspace. |

```bash
read -rs V && printf '%s' "$V" | scripts/secret.sh put moesif-application-id; unset V
```

These are generated and stored for you on first deploy, and backed up so that a
rebuilt instance can read data the old one wrote:

`workspace-admin-password`, `gateway-admin-password`, `thunderid-admin-password`,
`vm-ssh-private-key`, `workspace-key-*`, `gateway-key-aesgcm256-v1`.

> `destroy` deliberately leaves secrets in place. Without the key backups a
> rebuilt VM cannot decrypt anything the previous one encrypted.

## How versions work

`versions.env` is the only place a version is written down, and images are
pinned **by digest** rather than by tag — tags on this registry move when
update builds are published, so a tag does not describe what is running.

| Component | Version |
|---|---|
| AI Gateway (controller, runtime) | `2026.10.0` — STS channel |
| AI Workspace | `1.0.0.8` |
| Platform API | `0.16.0.10` |
| API Portal | `1.0.0.13` |
| ThunderID | `1.1.1` — public GHCR, no login needed |

The gateway is on the date-versioned STS line and the workspace is on the 1.x
line. They pair correctly because the workspace advertises which gateway
versions it will accept, in `platform_gateway_versions` in
`ai-workspace/config.toml`. That single line is what makes this combination
work; if you change the gateway version, change it there too.

To move to a newer build: pull the tag, read its digest, replace the digest in
`versions.env` with the date beside it, and redeploy. For anything larger,
stand up a second deployment with a different `DEMO` name, rehearse against it
and move DNS — rather than upgrading the instance someone is about to demo on.

## Layout

```
versions.env          image digests and install paths — the only version source
env.sh.example        deployment identity; copy to env.sh (gitignored)
infra.sh              AWS: VPC, subnet, gateway, security group, EIP, instance
Makefile              the operational entry points

ai-workspace/         config.toml, compose override, env example
gateway/              config.toml, compose override, env example
thunderid/            compose file and the three host-configuration templates
scripts/              deploy, certificates, health, power, teardown
demo/                 demo content: MCP servers, sample apps, runbook
```

The two `config.toml` files are the interesting part. Each is the pack's own
configuration with our changes marked `# CHANGED` or `# ADDED`, and each change
carries the reason — including several where the shipped default silently does
not work. They are worth reading before editing.

## Organization

The organization handle is the slug in every Portal URL
(`/api-portal/<handle>/views/default`) and is set in two places in
`ai-workspace/config.toml` — `[platform_api.auth.file.organization] id` and
`[api_portal.organization] handle`. **They must match**, or the Portal reports
a perfectly valid login as "Invalid username or password" and the real reason
(`organization_mismatch`) appears only in its log.

Both are seeded into one row on first boot and cannot be changed through the
API afterwards. Changing them means deleting the `platform-api-data` and
`api-portal-data` volumes so the row re-seeds, which also discards every API,
application and subscription in the Workspace. Decide the handle before you
build anything; afterwards it is expensive.

## Identity

ThunderID issues the tokens the gateway accepts. `make thunderid` must run
**before** `make gateway`, because the gateway's key-manager configuration is
read out of ThunderID's live discovery document rather than written by hand.

**Its issuer is the bare base URL** — `https://<host>:8090`, not the token
endpoint. Some providers use their token endpoint as the issuer, so the habit
does not transfer. `jwt-auth` has `validateIssuer` on by default and compares
the `iss` claim against the configured value, so getting this wrong rejects
every token with a 401 and nothing that names the cause. `make health` compares
the two and reports a mismatch as a mismatch.

Three configuration files turn the localhost quick-start into something serving
a real hostname: `deployment.yaml` for the backend and a `config.js` each for
the console and the Gate login app. All three are templates here, with the
hostname substituted at deploy time.

**Its state is not disposable.** `setup.sh` generates the TLS, JWT-signing and
encryption keys once, into a Docker volume. `docker compose down -v` deletes
them, and the next start generates new ones — invalidating every token already
issued and everything encrypted at rest. The admin password is ours rather than
generated, via `--admin-password`, so it is recoverable from Secrets Manager
instead of existing only in one terminal's scrollback.

Certificate renewals reach it. `scripts/deploy-certs.sh` replaces exactly
`server.cert` and `server.key` inside the certs volume and leaves the
setup-generated key material alone, then recreates only the server container.
Without that step a renewal leaves ThunderID on the old certificate and the
gateway's JWKS fetch starts failing verification — which also surfaces as a
401, with nothing mentioning TLS.

## Design notes

**Config as deltas.** The packs' `docker-compose.yaml` files are never edited.
Our changes live in `docker-compose.override.yaml` and in `config.toml`, so
moving to a new release means diffing our deltas against the new pack rather
than re-merging whole vendor files.

**One hostname per stack, ports distinguish the components.** Everything talks
to the public hostname even when the target is on the same box, because the
certificate cannot cover a Compose service name. `extra_hosts` with
`host-gateway` keeps that traffic on the machine, so the Platform API's port
9243 never has to be opened.

**Port 22 is closed by default.** `scripts/ssh.sh` opens it for your current
public IP for the duration, revoking any stale rule first. **Port 80 is never
opened** — certificates are issued over DNS-01, so nothing listens there.

**No AWS credentials live on the instance.** Certbot answers the DNS-01
challenge through an instance role whose policy grants exactly one thing:
writing `_acme-challenge` TXT records in one hosted zone. It cannot touch the A
records beside them, any other record type, or any other zone.

**Stop it when it is not in use.** `make stop` keeps the Elastic IP and the
disk, so DNS and certificates survive and `make start` brings it back. At
eu-west-1 rates a t3.xlarge left running costs about $142/month; stopped
outside office hours, about $45. That is a far larger saving than any choice of
region, which is worth around $11/month.

**Nothing is hand-edited on the VM.** If a change is worth keeping it belongs
in this repository. This is the rule that keeps `destroy` + `make all` an
honest recovery path rather than a hopeful one.

## Status

The deployment layer is complete and **not yet verified end to end** — no
instance has been stood up from this repository. The configuration is adapted
from a working STS deployment, so the pieces are proven individually, but
`infra.sh` in particular has not been run against a real AWS account.

Still to come, in `demo/`: the MCP servers, the sample applications, the
analytics generator and the demo runbook. ThunderID is deployed but no demo
users, applications or scopes are seeded yet — that is part of the same step.
