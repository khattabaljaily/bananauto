# Deploying BananAuto to bananauto.online

Nothing here runs by itself. Deploying, SSH to production, service restarts, DNS and certificates happen only when the owner asks, and
each production command is shown to the owner first (rules in `LocalServer/CLAUDE.md`).

**Target:** the production server (`ssh Server`), a **new** project beside the others: `/home/banan/projects/bananauto`, run by
`khattab:www-data`, gunicorn on `127.0.0.1:8120`, nginx, MySQL database `bananauto`, domain `bananauto.online` (+ `www`).
**This project runs on Python 3.12** (`/usr/bin/python3.12`, virtualenv `.env312`): Pillow 13 needs 3.11 or later. The system default (3.10) and the other projects are untouched. The first virtualenv `.env` (3.10, Django 4.2) is kept only as the way back from the 2026-11-30 upgrade.

## What was verified on the PC (2026-11-29/30)

- `manage.py check --deploy` with production-like secrets: only HSTS and SSL-redirect warnings, left on purpose (nginx / Cloudflare do both, as for TakeWing).
- A fresh install in a throw-away copy: `migrate` on an empty database, `collectstatic` (160 files), gunicorn with `DEBUG=false`: login, register, quote,
  static files, manifest, Leaflet all 200; wrong host 400; `/platform/` and `/orders/` redirect to login; cookies are `Secure`; `X-Frame-Options: DENY`.
- MySQL from scratch: the whole test suite (400 tests) builds its database with every migration on MySQL.
- Not testable here: Python 3.10 itself, nginx, certbot, the real DNS. Phase 4 below runs `check` and the tests inside the server's virtualenv before anything is switched on.

## Decisions the owner has to make first

1. **The code is on the branch `redesign/night-garage-i18n`, 45+ commits ahead of `origin/main`, nothing pushed.** The server clones `main`, so the branch has to be merged
   into `main` and pushed: only on the owner's order.
2. **Is there already a BananAuto on the server with real data?** If yes, do NOT deploy before a dry run of the migrations on a *copy* of that database
   (inventory 0004-0005, finance 0001-0006, payroll 0001, billing 0003-0004, core 0014 move old data) and `manage.py audit_books` on the copy. If not (a new site), the fresh-install path above is what runs.
3. **DNS:** an `A` record for `bananauto.online` and `www` to the server's IP (through Cloudflare like the other sites, or direct). Owner's action.
4. **AI:** `AI_TEXT_PROVIDER` is `deepseek` in the example. Customer complaints and car data are then sent to DeepSeek (not the customer's name, except in the WhatsApp message to the customer). The photo and plate-reading features need a Claude key and stay hidden without one.
5. **E-mail** (password reset): the `NOREPLY` SMTP account and its password.
6. **Sign-up:** new workshops wait for the owner's approval by default (`/platform/settings/`). Decide at launch whether sign-up is open, and the trial length.

## Phase 0: read-only checks on the server (nothing changes)

```bash
ssh Server
python3 --version                       # expect 3.10.x
ls /home/banan/projects                 # bananauto must not exist yet
ss -ltn | grep -E ':(8120)\b'           # port 8120 must be free; if not, pick another and change the unit + nginx
ls /etc/nginx/sites-enabled             # see the other sites; bananauto must not exist yet
mysql -e "SHOW DATABASES LIKE 'bananauto%'"   # the database must not exist yet (or you are doing an update, not a first install)
df -h /home                             # free space
```

## Phase 1: database (new, empty)

```bash
sudo mysql <<'SQL'
CREATE DATABASE bananauto CHARACTER SET utf8mb4 COLLATE utf8mb4_unicode_ci;
CREATE USER 'bananauto'@'localhost' IDENTIFIED BY '<a long random password, written down only for secrets.json>';
GRANT ALL PRIVILEGES ON bananauto.* TO 'bananauto'@'localhost';
SQL
```
Changes: one new database and one user with rights on that database only.

## Phase 2: code and virtualenv

```bash
cd /home/banan/projects && git clone git@github.com:khattabaljaily/bananauto.git && cd bananauto   # branch main (after the merge)
/usr/bin/python3.12 -m venv .env312
.env312/bin/pip install -r requirements.txt          # mysqlclient needs libmariadb-dev / default-libmysqlclient-dev (already there for the other projects)
mkdir -p media backups ~/logs
```

## Phase 3: secrets (only on the server, mode 600, never in git)

```bash
cp deploy/secrets.production.example.json secrets.json && chmod 600 secrets.json
.env312/bin/python -c "from django.core.management.utils import get_random_secret_key as k; print(k())"   # paste into SECRET_KEY
nano secrets.json    # SECRET_KEY, DATABASE.PASSWORD, EMAIL.NOREPLY.PASSWORD, DEEPSEEK_API_KEY (or empty)
```

## Phase 4: check before anything is switched on

```bash
.env312/bin/python manage.py check --deploy          # only the HSTS and SSL-redirect warnings are expected
.env312/bin/python manage.py migrate --noinput       # empty database: every migration runs from zero
.env312/bin/python manage.py collectstatic --noinput
.env312/bin/python manage.py test apps.console apps.core.test_ops   # optional but recommended: Python 3.10 on this server (the tests build their own test database; the MySQL user needs CREATE rights on test_bananauto, or skip this line)
.env312/bin/python manage.py createsuperuser         # the platform owner: no workshop; this account opens /platform/
```

## Phase 5: service and web server

```bash
sudo cp deploy/bananauto.service /etc/systemd/system/ && sudo systemctl daemon-reload
sudo systemctl enable --now bananauto && systemctl is-active bananauto
curl -sI http://127.0.0.1:8120/login/ -H "Host: bananauto.online" -H "X-Forwarded-Proto: https" | head -1      # 200

sudo cp deploy/nginx-bananauto-proxy.conf /etc/nginx/snippets/bananauto-proxy.conf
sudo cp deploy/nginx-bananauto.conf /etc/nginx/sites-available/bananauto
sudo ln -s /etc/nginx/sites-available/bananauto /etc/nginx/sites-enabled/bananauto
sudo nginx -t && sudo systemctl reload nginx
# after the DNS record points here:
sudo certbot --nginx --redirect -d bananauto.online -d www.bananauto.online      # the existing certbot.timer renews it
```
`www-data` must be able to read `staticfiles/` and `media/` (the unit runs as `khattab:www-data`; if nginx answers 403 on `/static/`, fix the folder group, do not open the whole home folder).

### Security settings in `secrets.json` (Khattab Test 2026-12-01)

| key | value on the server | why |
|---|---|---|
| `CLIENT_IP_HEADER` | `"HTTP_X_REAL_IP"` | sign-in and public-form limits use the address nginx writes, never one the visitor sends |
| `ADMIN_URL` | a private path ending in `/`, e.g. `"ops-7f3k2/"` | the Django admin does not answer at `/admin/` |
| `ADMINS` | `[["Banan", "<alert mailbox>"]]` | every 500 is e-mailed; it is also written to `logs/errors.log` and the journal |
| `BACKUP_COPY_TO` | an rsync target or a folder on another disk | the nightly backup leaves the server (see Phase 6) |
| `USE_REVERSE_PROXY_SSL_HEADER` | `true` | also turns on HTTPS redirect and HSTS (one year, **including every sub-domain**: before the first deploy make sure no sub-domain of the site is served over plain HTTP; `"SECURE_HSTS_INCLUDE_SUBDOMAINS": false` turns that part off; there is no preload) |
| `SESSION_HOURS` | `12` (default) | how long a sign-in lasts before the password is asked again |

If the site is behind **Cloudflare**, fill the `set_real_ip_from` lines at the top of the nginx file with Cloudflare's ranges and
`real_ip_header CF-Connecting-IP;`, and allow ports 80/443 only from those ranges in the firewall. The snippet removes any
`CF-Connecting-IP` a visitor sends before it reaches the app.

## Phase 6: crons (add to the `khattab` crontab, do not replace it)

`deploy/crontab.txt`: nightly `backup --keep 14` and weekly `audit_books`. **Copy `backups/` off the server regularly** (it holds customer data and the database);
a backup that lives only on the same disk is not a backup.

**Decision 2026-12-02: there is no second server yet; one will be bought later.** Until then `BACKUP_COPY_TO` stays empty and every
backup run prints a warning that nothing leaves the server. This is an accepted risk, not a solved one: if the server disk is lost,
the data and its backups are lost together. Until the second server exists, the cheapest protection is a manual copy of `backups/`
to an external disk or the owner's PC after any big day (only on the owner's order: it needs SSH to the server). When the server
exists: set `BACKUP_COPY_TO` to `user@host:/path/` (key-based rsync) and test one restore from the copy (`manage.py restore`).

## Phase 7: verify from outside

- `https://bananauto.online/login/` 200, the HTTP address redirects to HTTPS, `www` works, a certificate for both names.
- Register a test workshop: it must show the "request under review" page; approve it from `/platform/`; open an order, an invoice, a payment; print the invoice;
  open `/v/<token>/` (car passport), the emergency form (the map must load) and `/quote/`.
- `/platform/`: the overview, the settings (`contact_whatsapp`, trial days, maintenance mode off), the admin log, a backup from `/platform/backups/`.
- Smart diagnosis on the test workshop (if the DeepSeek key is set); the cost report in `/platform/ai/`.
- Delete the test workshop from its page (superuser password): a ZIP of its data lands in `backups/deleted-workshops/`.

## Every later update

On the PC: commit, merge into `main`, **push** (only when the owner orders it). On the server, after reading `git log`:

```bash
cd /home/banan/projects/bananauto && ./deploy/deploy.sh
```
It pulls, installs, runs `check --deploy`, takes a backup **before** migrating, migrates, collects static files, restarts the service and checks the login page.

## Rollback

- Code: `git log --oneline`, `git checkout <previous commit>`, `sudo systemctl restart bananauto`. If a migration already ran, restore the pre-migration backup with
  `manage.py restore` (the backup made by `deploy.sh`) instead of reversing migrations by hand.
- A bad first install: `sudo systemctl disable --now bananauto`, remove the nginx symlink and reload nginx; the other sites are untouched; the database `bananauto` can be dropped (only when the owner says so).

## Things that are deliberately open

- The Django admin answers at `ADMIN_URL` only (superusers); keep the superuser list short.
- Uploaded files in `/media/` are served by nginx without a login (their addresses are not listed anywhere, but they are not secret): customers' car photos and ticket screenshots. Do not upload anything sensitive.
- Map tiles come from OpenStreetMap's public servers: fine for a start; if emergency use grows, move to a tile provider with a key.
- HSTS is sent by Django for the host and all its sub-domains (`SECURE_HSTS_SECONDS`, one year; owner decision 2026-12-02), without preload.
- Uploaded pictures are re-encoded on upload (no GPS or other metadata, nothing appended), and `/media/` is served with
  `nosniff` and a sandbox policy.

## الصلاحيات وملفات الرفع (أول نشر بعد إضافتها)

1. `deploy.sh` يأخذ النسخة الاحتياطية ثم يطبق الترحيلات. موظفو المكتب الحاليون يأخذون صلاحياتهم السابقة نفسها.
2. `manage.py secure_uploads` يعرض ما سيتغير، ثم `manage.py secure_uploads --apply` ينقل التوقيعات إلى `media_private/` ويعطي الصور القديمة أسماء عشوائية.
3. تأكد أن مستخدم الخدمة يكتب في `media_private/`، ولا تضف له أي `location` في nginx.
4. أضف إلى إعداد nginx على الخادم منع `/media/signatures/` (انظر `deploy/nginx-bananauto.conf`)، ثم `nginx -t` وإعادة التحميل.
5. النسخ الاحتياطي يشمل `media_private/` تلقائياً.
