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
