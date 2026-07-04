#!/bin/bash
set -e

cd /opt/paos-dev
source venv/bin/activate

python -m compileall app.py core apps scripts

echo "PAOS dev code check passed."
