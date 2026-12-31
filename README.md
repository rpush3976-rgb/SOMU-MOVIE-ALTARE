# SOMU MOVIE BOX — Altare deploy repo

Python-only deployment repo for **Altare** (<https://altare.gg>) — a free, no-card, always-on host
with Asian regions. Zero third-party dependencies.

- Start command: `python py/app.py` (reads the `PORT` injected by Altare, binds `0.0.0.0`)
- Required env: `TELEGRAM_BOT_TOKEN`, `PUBLIC_URL` (`https://<app>.go.altare.global`), optional
  `STREAM_RELAY_URL` (defaults to `https://somu-moviebox.vercel.app`)
- Health check path: `/api/health`
- Video playback goes through the Vercel relay; posters load directly from the image CDN.

Full step-by-step instructions (including the important **Asia region** selection — never US/EU):
[`ALTARE_DEPLOY.md`](ALTARE_DEPLOY.md).

Full project with Vercel / Render / Docker / Northflank configs:
<https://github.com/rpush3976-rgb/SOMU-MOVIE>
