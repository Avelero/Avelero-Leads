#!/usr/bin/env bash
# deploy.sh -- run on the server by the operator via
#   gcloud compute ssh <vm> --zone=europe-west1-b --command="/opt/avelero-leads/deploy.sh"
#
# Pulls latest code, refreshes Python + Node deps, rebuilds the Next.js
# bundle, and restarts the web service. Safe to re-run -- every step is
# idempotent.
set -euo pipefail

REPO_DIR=${REPO_DIR:-/opt/avelero-leads}
cd "$REPO_DIR"

echo "[1/4] git pull ..."
git pull --ff-only

echo "[2/4] pip install -r requirements.txt ..."
./.venv/bin/pip install -r requirements.txt

echo "[3/4] npm install + next build ..."
cd web
npm install
npm run build
cd "$REPO_DIR"

echo "[4/4] installing pipeline-restart sudoers rule + restarting web ..."
sudo install -m 0440 -o root -g root \
    systemd/clay-restart.sudoers /etc/sudoers.d/clay-restart
sudo systemctl restart clay-web

echo "done."
