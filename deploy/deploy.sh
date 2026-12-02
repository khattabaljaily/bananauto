#!/bin/bash
# Update bananauto on the server. Run it ON THE SERVER as `khattab`, after reading `git log` / the diff, and only when the owner asks.
# The first install is described step by step in docs/DEPLOY.md.
set -euo pipefail
cd /home/banan/projects/bananauto
# The backup comes first, with the code that matches the current database: after `git pull` the new models can ask for
# columns that the migrations have not created yet, and the backup would fail.
.env312/bin/python manage.py backup --keep 14        # a restorable copy BEFORE pulling and migrating
git pull --ff-only
.env312/bin/pip install -q -r requirements.txt
.env312/bin/python manage.py check --deploy --fail-level ERROR
.env312/bin/python manage.py migrate --noinput
.env312/bin/python manage.py secure_uploads --apply   # old uploads to random names / private folder (safe to repeat)
.env312/bin/python manage.py collectstatic --noinput | tail -1
sudo -n systemctl restart bananauto
sleep 3
systemctl is-active bananauto
curl -s -o /dev/null -w "Site: %{http_code}\n" https://bananauto.online/login/
git log --oneline -1
