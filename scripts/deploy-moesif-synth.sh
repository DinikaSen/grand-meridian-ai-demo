#!/usr/bin/env bash
# Installs the synthetic Moesif traffic job on the demo VM.
# Run from your machine:  make moesif-synth
#
# Copies the generator, installs the 15-minute cron job and runs one tick so
# you can see it post. Rerunnable.
#
# It does NOT backfill history. Moesif events cannot be deleted, so that is a
# deliberate one-off; see tools/moesif-synth/README.md.
set -euo pipefail
cd "$(dirname "$0")/.." && source ./env.sh

scripts/ssh.sh open
tar czf - -C tools/moesif-synth generate.py moesif-synth-tick.sh cron.d-moesif-synth | scripts/ssh.sh '
  set -e
  mkdir -p /opt/wso2/moesif-synth && tar xzf - --no-same-owner -C /opt/wso2/moesif-synth
  chmod 755 /opt/wso2/moesif-synth/generate.py
  sudo install -m 755 /opt/wso2/moesif-synth/moesif-synth-tick.sh /usr/local/bin/moesif-synth-tick.sh
  sudo install -m 644 -o root -g root /opt/wso2/moesif-synth/cron.d-moesif-synth /etc/cron.d/moesif-synth
  echo "== one tick now"
  sudo /usr/local/bin/moesif-synth-tick.sh | sudo tee -a /var/log/moesif-synth.log
' 2>&1 | grep -v '^SSH open'
