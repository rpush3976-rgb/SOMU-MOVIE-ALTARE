# Deploy SOMU MOVIE BOX on Altare (Always Free, no card, Asia regions)

Altare is the best **free + no-credit-card + always-on** alternative found for this app (checked
31 Dec 2026):

- **Always Free**: 1 app, **4 GiB RAM**, 125% CPU, 15 GiB disk, no trial expiry, **no payment
  details required**.
- **Always on** — apps do not sleep or cold-start on any plan.
- **Asia regions** — the console offers free standard locations such as **Singapore**, **Bangkok**
  and **Jakarta** (availability changes; pick whichever Asian region is offered). MovieBox blocks
  US / EU / Hong Kong, so never pick Amsterdam, Frankfurt or a US region.
- Deploys straight from GitHub (Python runtime, no Docker needed) and gives an HTTPS URL like
  `https://<app>.go.altare.global`.
- Video bytes still go through the Vercel relay (`https://somu-moviebox.vercel.app/api/stream`), so
  Altare only serves small gzipped API JSON, static files and the Telegram bot.

> Caveats before you start — read these:
> - **Phone verification is required on the free plan.** You must install the Altare mobile app
>   and verify your phone number from it (the console may also ask you to link Discord). One phone
>   can verify one account.
> - Altare is a young/small platform. Users report occasional node outages and servers being
>   recreated. This repo deploys from GitHub on every push, so re-deploying is quick, but do not
>   treat Altare as your only long-term host.
> - The docs quote slightly different free allowances in different places (4 GiB / 125% / 1 app
>   slot vs. 6 GiB / 150% / 4 slots). The console is the source of truth.

---

## 1. What you need

1. An **Altare account** — <https://console.altare.gg/> (Google or email sign-up, no card).
2. The **Altare mobile app** (Android / iOS) — verify your phone number when prompted. If the
   console also asks to link Discord, do that too; the free server does not start until the
   verification gates are complete.
3. A GitHub repo with this code:
   - **Altare-ready public repo (easiest): `rpush3976-rgb/SOMU-MOVIE-ALTARE`** (branch `master`)
     — contains only the Python web app + bot, with no `package.json`, so Altare auto-detects
     Python. Paste `rpush3976-rgb/SOMU-MOVIE-ALTARE` into **"Or deploy any public repository"**.
   - Or the full public repo: **`rpush3976-rgb/SOMU-MOVIE`** (branch `master`) — also works, but
     override the runtime to Python if Altare picks Node because of `package.json`.
   - Or private: **`rpush3976-rgb/SOMU-MOVIE-APP`** (branch `master`) — connect the Altare GitHub
     App so it can read the repo.

   Because public repos have no token file, you must set `TELEGRAM_BOT_TOKEN` in Altare.
4. A **valid Telegram bot token** from @BotFather (`TELEGRAM_BOT_TOKEN`). If the bot is optional
   right now, deploy the website first and add the token later.

---

## 2. Create the app

1. Open <https://console.altare.gg/apps/new> → **New app**.
2. On the template screen, find **"Or deploy any public repository"** and paste:

   ```
   rpush3976-rgb/SOMU-MOVIE-ALTARE
   ```

   (or `https://github.com/rpush3976-rgb/SOMU-MOVIE-ALTARE`). For the private repo instead,
   **Connect GitHub** → install the Altare GitHub App → pick `SOMU-MOVIE-APP`.
3. **Region check before Continue:** the bottom bar on this screen shows the selected location
   and size, e.g. `Los Angeles, United States – 4 GiB · 125% · 15 GiB`. **Change it to an Asian
   region** — **Singapore** if offered, otherwise **Bangkok** or **Jakarta**. If it is stuck on
   Los Angeles / any US or EU location, do **not** create the app (MovieBox returns `440`).
4. Continue → **Check Build and run**. Branch: **`master`**. For the Altare-ready repo Altare
   should auto-detect **Python**; verify these exact values (and if it picked Node.js, override to
   Python — the full `SOMU-MOVIE` repo has both `package.json` and Python files):

   | Field | Value |
   | --- | --- |
   | Runtime | **Python 3.12** or **3.13** (`.python-version` is `3.12.3`) |
   | Branch | `master` |
   | Root directory | `/` |
   | Install command | `pip install -r requirements.txt` |
   | Build command | *(leave empty)* |
   | Start command | `python py/app.py` |

   `Procfile` already has `web: python py/app.py`, so Altare can also read it — but verify the
   start command above.
5. **Region**: pick the free **Asia** region shown in the console — **Singapore** if available,
   otherwise **Bangkok** or **Jakarta**. Do **not** pick Amsterdam / Frankfurt / any US region.
   (Region cannot be changed later without recreating the app.)
6. **Size**: **512 MB** RAM is plenty (the app uses ~50–80 MB). 1 GB is also fine inside the free
   pool.
7. Name it e.g. `somu-movie-box` and **Create app**. The first deploy starts immediately.

The app listens on the platform-provided `PORT` and on `0.0.0.0` automatically — do **not**
hard-code or override `PORT`.

---

## 3. Environment variables

Open the app → **Variables** (or Environment) and add:

| Variable | Value |
| --- | --- |
| `TELEGRAM_BOT_TOKEN` | your BotFather token (mark as secret) |
| `STREAM_RELAY_URL` | `https://somu-moviebox.vercel.app` |
| `HOST` | `0.0.0.0` (optional; the app already binds `0.0.0.0` when `PORT` is set) |
| `PUBLIC_URL` | **recommended** — your exact app HTTPS origin from the **Network** page, e.g. `https://<name>-<short>.go.altare.global` (Altare also sets `ALTARE_URL` automatically; an explicit `PUBLIC_URL` always wins and prevents old URLs) |

**Telegram BotFather (optional):** bot ke **Watch Online** buttons ab normal **URL buttons** hain,
isliye koi BotFather domain binding zaroori nahi — button seedha Altare URL browser/in-app browser
me kholta hai. Bot start hote hi persistent **Menu** button ko current URL par set karne ki koshish
karta hai; agar Telegram web_app menu button reject kare (BotFather me Domain set nahi hai) to wo
automatically default commands menu par reset ho jata hai (purana Render URL hat jayega).
Agar aap web_app menu button chahte ho to @BotFather → `/mybots` → bot → Bot Settings → **Domain**
→ `server-m-bm8f.go.altare.global` (bina `https://`) set kar do.

Do **not** set `SOMU_DISABLE_BOT=1`, `TELEGRAM_WEBHOOK=1`, or `PORT`.
`SOMU_KEEPALIVE` / `KEEPALIVE` are not needed — Altare apps never sleep.

Health check (if the app settings have a health-check path / `ALTARE_HEALTH_PATH` field): set it
to **`/api/health`**.

Saving variables triggers a redeploy.

---

## 4. Find your app URL (`PUBLIC_URL` is now optional)

Altare injects **`ALTARE_URL`** (your app's real HTTPS address) into every app, and the latest
code uses it automatically — so `PUBLIC_URL` is no longer required.

1. Open the app → **Network**. The default address is `<app-name>.go.altare.global`; if that name
   was already taken on Altare, a short random ending is added, like
   `https://somu-movie-box-a1b2.go.altare.global`.
2. Copy the exact HTTPS origin (no trailing slash) — you need it only to open/test the site.
3. If the Telegram **Watch Online** button still opens `127.0.0.1`, add the variable manually:

   ```
   PUBLIC_URL=https://<exact-address-from-network-page>
   ```

4. Save (redeploy).

---

## 5. Verify

```bash
URL=https://<your-app-address>.go.altare.global   # copy from Network page

curl -sS "$URL/api/health"
# Expect: ok:true, release:"2026-12-31.3", streamRelay:"https://somu-moviebox.vercel.app",
#         bot.configured:true, bot.running:true, bot.username:"somumovieboxbot"

curl -sS --compressed "$URL/api/search?q=avatar&page=1&perPage=5" | head -c 300
# Expect: JSON with results (not 440 / "Service not available in current region")

curl -sSI "$URL/" | head -n 5
# Expect: HTTP/2 200
```

Then on your phone:

- Open the `go.altare.global` URL → Home loads, posters come from the image CDN, search works.
- Play a title and check DevTools/network: video requests go to
  `https://somu-moviebox.vercel.app/api/stream?...`, not to Altare.
- Telegram: send `/start` to **@somumovieboxbot** → menu appears; **Watch Online** opens the Altare
  URL; `/download` buttons use the Vercel relay.

---

## 6. Troubleshooting

| Symptom | Fix |
| --- | --- |
| Build runs `npm install` / fails on Node | Runtime autodetected Node because of root `package.json`. Edit the app → set Runtime **Python 3.12**, Install `pip install -r requirements.txt`, Build empty, Start `python py/app.py`. |
| Search/play returns `440` / `Service not available in current region` | App is in a blocked region (US / EU / Hong Kong / Amsterdam). Delete the app and recreate it in **Singapore / Bangkok / Jakarta**. |
| App crashes / port error on start | Do not set `PORT` yourself; Altare injects it and `py/app.py` reads it. Ensure Start command is `python py/app.py`. |
| `bot.configured: false` in `/api/health` | `TELEGRAM_BOT_TOKEN` is missing or the token is invalid (old local token returns 401 — get a fresh one from @BotFather). |
| Telegram button shows **"Service suspended by owner"** | That is the old **Render** URL saved inside old Telegram messages / the persistent Menu button. Set `PUBLIC_URL=https://<your-app>.go.altare.global` in Altare, redeploy (release `2026-12-31.3`+), then send **`/start`** to @somumovieboxbot to get fresh buttons. The newest bot also calls `setChatMenuButton` on start to fix the persistent Menu button. |
| Telegram shows **"Bot domain invalid"** | Release `2026-12-31.3`+ uses normal URL buttons (no domain needed) — redeploy and send `/start`. For web_app menu buttons: @BotFather → `/mybots` → bot → Bot Settings → **Domain** → `server-m-bm8f.go.altare.global`. |
| Telegram Web App button opens `127.0.0.1` | Set `PUBLIC_URL` to the exact URL shown on the app's **Network** page and redeploy (or update to the latest repo, which reads Altare's automatic `ALTARE_URL`). |
| Health check: verify the bot's URL | `GET /api/health` now includes `"publicUrl":"https://..."` and `"release":"2026-12-31.3"` — if `publicUrl` is not your Altare URL, `PUBLIC_URL` is missing/wrong. |
| Console says hosting locked / app won't start | Complete phone verification in the Altare mobile app and link Discord if asked. Free hosting needs both gates until the first purchase. |
| Deployment disappears / node outage | Altare is a young platform. Push any commit (or click Redeploy) to rebuild; keep Render as the fallback. |

---

## 7. Other free no-card options checked (31 Dec 2026)

| Option | Verdict |
| --- | --- |
| **Render Free** (Singapore) | Already deployed; quota resets **1 Jan 00:00 UTC / 05:30 IST**. With the Vercel relay + direct CDN posters, 5 GB is no longer an issue. Best reliability. |
| **Railway Free** | $5/month credit, no card, bot polling keeps it awake — but Free plan does **not** let you pick the region (Singapore only during the 30-day trial), and usage can exhaust the credit. |
| **Leapcell Hobby** | Free, no card, serverless, Japan/Asia region. 3 GB-hours + 100k invocations + 2 GB network per month; bot must use **webhook** mode (`TELEGRAM_WEBHOOK=1` + `./set-webhook.sh`) because background polling is suspended when idle. |
| **Abasthan** | Indian platform, first app free, no card, 512 MB / 0.1 vCPU, India hardware. Sleeps after 90 min without visits (needs `KEEPALIVE=1` + `PUBLIC_URL` self-ping); open beta and terms restrict traffic-forwarding apps. |
| **Altare** | This guide — free, no card, always-on, 4 GiB, Asia regions; phone + Discord verification and young-platform stability caveats. |
| Northflank Sandbox | Good but **requires a card** for verification. |
| ClawCloud Run / Zeabur | Both shut down in 2026. |
| Hostless / DeployVera / Deplexo / EthioDeploy | EU / Turkey / France servers only — MovieBox geo-blocked. |
| VisiHost / Koyeb / Back4App / HF Spaces | Free tier closed, paid-only, expiring containers, or US-only. |
