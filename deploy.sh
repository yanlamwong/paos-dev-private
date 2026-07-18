#!/bin/bash
set -e

echo "Updating requirements.txt..."
cd /opt/paos-dev
source .venv/bin/activate
python -m pip freeze > requirements.txt
deactivate

echo "Copying dev code to production..."
sudo rsync -av --delete /opt/paos-dev/ /opt/paos/ \
  --exclude ".venv" \
  --exclude "__pycache__" \
  --exclude ".git" \
  --exclude "data/cache" \
  --exclude "data/logs" \
  --exclude "deploy.sh"

echo "Installing production requirements..."
cd /opt/paos
source .venv/bin/activate
python -m pip install -r requirements.txt
deactivate

echo "Restarting PAOS production service..."
sudo systemctl restart paos

echo "Checking service status..."
sudo systemctl status paos --no-pager
