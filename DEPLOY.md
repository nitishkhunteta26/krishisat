# Deploying KrishiSat on the OVH box

This app runs alongside your other services (ArogyaOS, Haanji, TSATWebsite). It
is published only on **localhost:8090**, and your existing reverse proxy routes a
subdomain (e.g. `crop.yourdomain.com`) to it. Pick **Docker** (recommended, keeps
its numpy/matplotlib deps isolated) *or* **bare-metal systemd**.

> Before you start: decide a **subdomain**, confirm **port 8090** is free
> (`sudo ss -ltnp | grep 8090`), and have your **Copernicus + data.gov keys**.

---

## 0. Get the code + secrets onto the box

```bash
sudo mkdir -p /opt/krishisat && sudo chown "$USER" /opt/krishisat
# copy the repo here (git clone / scp / rsync), then:
cd /opt/krishisat
cp .env.example .env
nano .env         # paste CDSE_CLIENT_ID/SECRET and DATA_GOV_API_KEY (or leave blank = demo)
```

`.env` and `data/` are gitignored — keep the real keys only on the server.

---

## Option A — Docker (recommended)

```bash
cd /opt/krishisat
docker compose up -d --build
docker compose logs -f          # watch startup; Ctrl-C to stop watching
curl -s localhost:8090/api/status   # {"data_source": ...} => it's up
```

- Data persists in `/opt/krishisat/data` (SQLite DB + uploaded scouting photos).
- Update later: `git pull && docker compose up -d --build`.
- If your proxy (e.g. Traefik) uses a shared docker network, edit
  `docker-compose.yml`: drop the `ports:` block and attach to that network.

## Option B — Bare-metal systemd

```bash
cd /opt/krishisat
python3 -m venv .venv
.venv/bin/pip install -r requirements.txt gunicorn
sudo cp deploy/krishisat.service /etc/systemd/system/
sudo systemctl daemon-reload && sudo systemctl enable --now krishisat
systemctl status krishisat
curl -s localhost:8090/api/status
```

(Needs Python 3.10+. The box's `www-data` user must own `data/`:
`sudo chown -R www-data:www-data /opt/krishisat/data`.)

---

## 1. Route a subdomain through your reverse proxy

Point DNS `crop.yourdomain.com` (A/AAAA) at the box, then add ONE vhost that
matches whatever already fronts your other apps:

- **nginx:** copy `deploy/nginx-krishisat.conf` to
  `/etc/nginx/sites-available/krishisat`, edit `server_name`, symlink into
  `sites-enabled/`, `sudo nginx -t && sudo systemctl reload nginx`, then TLS with
  `sudo certbot --nginx -d crop.yourdomain.com`.
- **Caddy:** append `deploy/Caddyfile.snippet` to your Caddyfile (auto-HTTPS),
  `sudo caddy reload`.

**Both are pre-set with the two things this app needs:** a **180 s read timeout**
(slow Copernicus + PDF/map rendering) and a **12 MB upload limit** (scouting
photos). Don't drop those or `report.pdf` and photo uploads will fail.

---

## 2. Verify

Open `https://crop.yourdomain.com`, draw/select a field, and hit
**View all details** and **Soil health report (PDF)**. The header badge shows
**LIVE** if the Copernicus keys are set, else **DEMO**.

---

## 3. Daily tasks (optional proactive push)

Each field now has a fresh daily actionable list at
`GET /api/fields/{id}/daily-tasks` (pull, always works) and an optional
proactive push at `POST /api/fields/{id}/daily-tasks/send`. The latter is
intended for an external cron/systemd timer (no in-process scheduler, to stay
safe across gunicorn workers).

**Example host crontab** — fires at `daily_push_time` (default 08:00 local box
time) and pushes today's list to every field that has an owner phone + FCM
token:

```bash
# /etc/cron.d/krishisat-daily-tasks
# Runs at 08:00 every day; adjust DAILY_PUSH_TIME in .env if you change it.
0 8 * * *    /opt/krishisat/.venv/bin/python /opt/krishisat/tools/daily_push_cron.py
```

`tools/daily_push_cron.py` (example — adapt to your box):

```python
import asyncio, os
import httpx
from app.main import app   # or import the router/service directly

API_KEY = os.getenv("KRISHISAT_CRON_API_KEY")  # one of API_KEYS
BASE = "http://127.0.0.1:8000"

async def main():
    # NOTE: this app has no "list all fields" admin endpoint; iterate the
    # farmer's fields you know, or add an admin list if you want full coverage.
    fields = [...]  # [(field_id,)] for this deployment
    async with httpx.AsyncClient(timeout=60) as client:
        for (field_id,) in fields:
            r = await client.post(
                f"{BASE}/api/fields/{field_id}/daily-tasks/send",
                headers={"X-API-Key": API_KEY},)
            print(field_id, r.status_code, r.text)

asyncio.run(main())
```

- Push is silently skipped (reported as `sent=false` with a reason) when
  `FIREBASE_SERVICE_ACCOUNT` is not set; the pull endpoint still works, so
  farmers always have a guaranteed path.
- The per-field list is cached for `daily_cache_ttl` (default 24 h) keyed on
  `(field_id, task_date)`, so each field pays the analysis cost once per day.
- Completion is tracked per day in `daily_task_completions`; an item done today
  reappears tomorrow if the condition persists.

---

## Two websites on the box (genie.balwaan.com + krishisat.purplesweetbox.com)

Both run from the **same image** (one push to `main` redeploys both), but each
has its own branding, database and port — `docker-compose.yml` defines both:

| Container       | Port (localhost) | Domain                         | `APP_BRAND` | Data dir                        |
|-----------------|------------------|--------------------------------|-------------|---------------------------------|
| `krishisat`     | 8090             | `genie.balwaan.com`            | `balwaan`   | `/opt/krishisat/data`           |
| `krishisat-web` | 8091             | `krishisat.purplesweetbox.com` | `krishisat` | `/opt/krishisat/data-krishisat` |

They share `/opt/krishisat/.env` (API keys, Copernicus, translation, Firebase).
`APP_BRAND` (see `app/branding.py`) switches the portal name/logo/favicon, the
`/docs` title and the website printed in the PDF footer; it defaults to
`balwaan`.

**One-time switch-over** (after the first deploy that contains `krishisat-web`):

```bash
# krishisat.purplesweetbox.com used to proxy to the genie container (:8090).
# Point it (both the :80 and certbot's :443 server blocks) at :8091 instead:
grep -n proxy_pass /etc/nginx/sites-available/krishisat
sudo sed -i 's#127.0.0.1:8090#127.0.0.1:8091#g' /etc/nginx/sites-available/krishisat
sudo nginx -t && sudo systemctl reload nginx
curl -s localhost:8091/api/status          # new site up
```

Leave `/etc/nginx/sites-available/genie` untouched (still :8090). Back up
`data-krishisat/` alongside `data/`.

---

## Notes & sizing

- **Memory:** each of the 3 gunicorn workers loads numpy/matplotlib (~120 MB) —
  budget ~400 MB. Lower `-w` to 2 if the box is tight; raise for more traffic.
- **Outbound:** the box must reach `dataspace.copernicus.eu`,
  `api.open-meteo.com`, `api.data.gov.in`, `nominatim.openstreetmap.org`
  (all HTTPS, open by default on OVH). The browser also loads Leaflet/Chart.js
  from CDNs and Esri map tiles.
- **Backups:** back up `/opt/krishisat/data` (fields DB + photos). That's the only
  stateful directory.
- **Static caching:** the app currently sends `no-cache` on assets (dev-friendly).
  For production you can serve `static/` directly from nginx/Caddy with normal
  caching if you want, but it's optional — the app is fine as-is.
