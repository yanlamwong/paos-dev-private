#!/bin/bash
set -e

echo "Checking dev code first..."
cd /opt/paos-dev
source venv/bin/activate
python -m compileall app.py core apps scripts

echo "Syncing dev to production..."

rsync -av \
  --exclude venv \
  --exclude .env \
  --exclude secrets \
  --exclude __pycache__ \
  --exclude "*.pyc" \
  /opt/paos-dev/ /opt/paos/

echo "Updating production packages..."
cd /opt/paos
source venv/bin/activate
pip install -r requirements.txt

echo "Restarting production PAOS..."
sudo systemctl daemon-reload
sudo systemctl restart paos
systemctl status paos --no-pager

echo "Deployment complete."
