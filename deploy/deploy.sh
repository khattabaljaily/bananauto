#!/bin/bash
# Update bananauto on the server. Run it ON THE SERVER as `khattab`, after reading `git log` / the diff, and only when the owner asks.
# The first install is described step by step in docs/DEPLOY.md.
set -euo pipefail
cd /home/banan/projects/bananauto
git pull --ff-only
.env/bin/pip install -q -r requirements.txt
.env/bin/python manage.py check --deploy --fail-level ERROR
.env/bin/python manage.py backup --keep 14        # a restorable copy BEFORE migrating
.env/bin/python manage.py migrate --noinput
.env/bin/python manage.py collectstatic --noinput | tail -1
sudo -n systemctl restart bananauto
sleep 3
systemctl is-active bananauto
curl -s -o /dev/null -w "Site: %{http_code}\n" https://bananauto.online/login/
git log --oneline -1
