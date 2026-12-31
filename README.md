# SOMU MOVIE BOX

**SOMU MOVIE BOX** is a self-hosted, mobile-first web cinema client for the MovieBox (`aoneroom`)
API with a dark, cinematic interface inspired by the original app: browse Home, Movies, TV Shows,
Anime and Kids tabs, search with suggestions, view title details/cast/episodes/audio languages, and
stream episodes or movies right in the browser with quality switching and subtitles.

Built from the API recovered from `MovieBox.apk`. The extracted protocol (hosts, secrets, request
signing, endpoints, web play, playback requirements) is documented in [`API_SPEC.md`](API_SPEC.md).

> SOMU MOVIE BOX is an unofficial personal project, not affiliated with MovieBox/aoneroom. Use it
> only in ways that comply with applicable law and the service's terms.

## Quick start (local)

Requirements: Node.js 18+ (no npm dependencies).

```bash
cd moviebox-web
node test/server.js             # serves http://127.0.0.1:8090
# or
PORT=9000 node test/server.js
```

Then open **http://127.0.0.1:8090** in the browser. The harness binds to `127.0.0.1` only.

Python edition (standard library only — no pip packages, no Node needed):

```bash
python3 py/server.py            # web app + API on http://127.0.0.1:8090
python3 py/bot.py               # Telegram bot only (needs TELEGRAM_BOT_TOKEN)
python3 py/app.py               # web app + Telegram bot together (single process)
```

## Hosting online for free (region matters!)

MovieBox geo-blocks its API/CDN by IP region. Requests from US / EU / Hong Kong datacenter IPs get
`403 {"code":403,"reason":"FORBIDDEN","message":"Service not available in current region"}` — that is
why Vercel's default region (`iad1`, Washington DC) fails. Requests from **India and Singapore** work,
including datacenter IPs. Always pick a host/region in India or Singapore.

### Option C — Vercel Mumbai (Node edition) + webhook bot — fastest, no card

`vercel.json` already sets `"regions": ["bom1"]` (Mumbai) and `maxDuration: 300`. Deploy with
`npx vercel login` + `npx vercel --prod --yes`, set `TELEGRAM_BOT_TOKEN`, then run
`./set-webhook.sh https://<project>.vercel.app`. Details in [Deploy to Vercel](#deploy-to-vercel).

### Option D — Northflank Sandbox (free, always-on, Singapore/Delhi) — Render alternative

Northflank's Developer Sandbox is free within a $20/month resource cap, **never sleeps**, and
supports **Asia Southeast (Singapore)** and **Asia South (Delhi)** regions. It builds directly from
this repo's `Dockerfile` and runs the web app + Telegram bot in one service.

- Requires a **valid payment method for verification** (usage inside the Sandbox cap is not charged).
- Use plan **`nf-compute-20`** (0.2 vCPU / 512 MB, $5.40/month inside the cap), port **8090** HTTP
  public, health check `/api/health`, and set `TELEGRAM_BOT_TOKEN` + `PUBLIC_URL`.
- Step-by-step dashboard and CLI instructions: [`NORTHFLANK_DEPLOY.md`](NORTHFLANK_DEPLOY.md).
- Ready CLI service definition: [`northflank-service.json`](northflank-service.json).

### Option E — Altare (free, no card, always-on, Asia regions)

Altare's **Always Free** plan gives 1 always-on app (4 GiB RAM, 125% CPU, 15 GiB disk), needs **no
payment method**, and offers free Asia regions (Singapore / Bangkok / Jakarta depending on
availability). It deploys Python straight from GitHub and gives an HTTPS `*.go.altare.global` URL.

- Free-plan signup requires **phone verification in the Altare mobile app** (and usually a linked
  Discord account); Altare is a young platform, so keep Render as fallback.
- Runtime **Python 3.12** (autodetection may pick Node because of `package.json`), start command
  `python py/app.py`, variables `TELEGRAM_BOT_TOKEN`, `PUBLIC_URL`, `STREAM_RELAY_URL`; health path
  `/api/health`.
- Step-by-step guide: [`ALTARE_DEPLOY.md`](ALTARE_DEPLOY.md).

### Option A — Render (free, Python, Singapore) — recommended for the bot

`render.yaml` is a ready Blueprint that runs the web app **and** the Telegram bot in one Python
service (`python py/app.py`), region **singapore**, plan **free**, no card needed.

1. Push this repo to GitHub (public).
2. Open <https://dashboard.render.com/blueprints> → **New Blueprint Instance** → pick the repo.
3. When prompted, set **`TELEGRAM_BOT_TOKEN`** to your BotFather token → **Apply**.
4. Render builds (`pip install -r requirements.txt`, nothing to install) and starts
   `python py/app.py`. Your app is live at `https://<service>.onrender.com` and the bot starts
   polling automatically (it uses the Render URL for Web App / stream buttons).

Free-plan notes: the service sleeps after 15 minutes without inbound traffic, and one always-on
service fits inside the 750 free instance-hours/month. `py/app.py` automatically sends a keep-alive
request to itself every 10 minutes when `RENDER_EXTERNAL_URL` is present (Render sets it), so it does
not fall asleep. Free outbound bandwidth is 5 GB/month, but video bytes now go through the Vercel
relay and posters load directly from the image CDN, so Render only carries small gzipped API JSON
and bot text — normal watching no longer uses up the 5 GB quota.

### Option B — any Mumbai / Singapore VPS or container host

Works on Northflank (Singapore / Delhi), Railway, Fly.io (Mumbai `bom`), DigitalOcean Bangalore,
Oracle Cloud Always Free (Mumbai), Hostinger VPS India, or any Docker host:

```bash
docker build -t somu-movie-box .
docker run -d -p 8090:8090 -e TELEGRAM_BOT_TOKEN=123:abc --name somu somu-movie-box
# or without Docker:
TELEGRAM_BOT_TOKEN=123:abc PORT=10000 python3 py/app.py
```

Put HTTPS in front (Caddy / Nginx / the host's proxy). The bot's Web App buttons use `PUBLIC_URL`
(set it explicitly if the platform does not provide one).

Environment variables (Python / Docker):

| Variable | Purpose |
| --- | --- |
| `PORT` / `HOST` | Listen port / bind address (`0.0.0.0` automatically when `PORT` is set) |
| `TELEGRAM_BOT_TOKEN` | Enables the Telegram bot. Also read from `telegram-token.txt` or `/tmp/opencode/tg_token.txt` |
| `PUBLIC_URL` | Public origin for Web App + stream buttons (auto-detected on Render/Vercel/tunnel; **set manually on Northflank / Altare / VPS**) |
| `STREAM_RELAY_URL` | Video relay base URL (default `https://somu-moviebox.vercel.app`; set `off` to use this host's own `/api/stream`) |
| `RENDER_EXTERNAL_URL` | Set by Render; enables the 10-minute self keep-alive ping |
| `TELEGRAM_WEBHOOK=1` | Do not start long polling; use `POST /api/telegram` as webhook instead |
| `SOMU_DISABLE_BOT=1` | Run only the web server |
| `MOVIEBOX_PROXY` | Optional HTTP CONNECT proxy for upstream calls |

## Deploy to Vercel

This project is a standard Vercel app (Node serverless functions + static files). `vercel.json`
already pins the function to **Mumbai (`bom1`)** — the default US region is geo-blocked upstream.

Deploy from the CLI (no GitHub push needed):

```bash
npx vercel login          # approve the device link on your phone
npx vercel --prod --yes   # deploy this folder to production
```

Or push this folder to a Git repo and use *Import Project* in the Vercel dashboard (framework
auto-detected: None → **Deploy**). The site is live at `https://<project>.vercel.app`.

### Telegram bot on Vercel (webhook mode)

Vercel functions cannot long-poll `getUpdates`, so the same bot code (`lib/tgbot.js`) is exposed as a
webhook at `POST /api/telegram`:

1. Add the environment variable `TELEGRAM_BOT_TOKEN` = your BotFather token in Vercel
   (Settings → Environment Variables) and redeploy, **or** pass `--env TELEGRAM_BOT_TOKEN=123:abc`
   to `npx vercel --prod`.
2. Point Telegram at the deployment (removes any polling/webhook first):

   ```bash
   ./set-webhook.sh https://<project>.vercel.app
   ```

   This calls `deleteWebhook` then `setWebhook` with
   `secret_token = sha256("somu-webhook:" + token).hexdigest()[:40]` and
   `allowed_updates = ["message", "callback_query"]`.
3. Stop any locally running `node telegram-bot.js` / `py/bot.py` while the webhook is active
   (Telegram allows only one delivery method).
4. To go back to local polling: `./set-webhook.sh --delete` (or `./set-webhook.sh <url> --delete`).

Serverless notes: the Telegram watchlist lives in `/tmp` (ephemeral — it may reset when the function
cold-starts); buttons, search, trending, categories, posters, quality links and preview uploads all
work the same as the polling bot. `GET /api/telegram` returns `{"ok":true,"service":"somu-telegram-webhook"}`.

Layout that Vercel uses:

| Path | Role |
| --- | --- |
| `index.html` | SPA shell (served at `/`, and as the SPA fallback) |
| `api/[...path].js` | Serverless function handling **all** `/api/*` routes |
| `lib/api.js` | Route logic + image/stream/subtitle proxies |
| `lib/mbox.js` | MovieBox client (signing, visitor token, host rotation, web play) |
| `lib/transport.js` | HTTP(S) client with optional proxy tunnel |
| `static/` | CSS, JS, logos (served as static assets) |
| `test/server.js` | Local dev harness mimicking Vercel |

Environment variables (Vercel → Settings → Environment Variables, optional):

| Variable | Default | Purpose |
| --- | --- | --- |
| `MOVIEBOX_PROTECT` | `1` | Set `0` to disable the same-origin guard on `/api/*` |
| `MOVIEBOX_ALLOWED_ORIGINS` | unset | Extra comma-separated origins allowed to call `/api/*` |
| `MOVIEBOX_ALLOW_ANY_STREAM_HOST` | unset | `1` disables the video/subtitle CDN host allow-list |
| `MOVIEBOX_PROXY` | unset | Outbound HTTP/SOCKS proxy if the hosting IP is blocked upstream |
| `TELEGRAM_BOT_TOKEN` | unset | Enables `POST /api/telegram` webhook handling |
| `PUBLIC_URL` | auto | Public origin for Web App / stream buttons (auto on Vercel/Render/tunnel) |

> If the API starts returning `visitor-login HTTP 403` ("Service not available in current region"),
> the function is running in a blocked region. Keep `"regions": ["bom1"]` (Mumbai — India and
> Singapore egress work; US/EU/Hong Kong are blocked), or set `MOVIEBOX_PROXY`. Function duration is
> capped (5 min on Hobby, set in `vercel.json`), so very long playback is better on a long-running
> host such as Render/VPS. Vercel's serverless functions cannot long-poll the Telegram bot — use the
> `/api/telegram` webhook above, or host `py/app.py` on Render.

## Features

- **Premium SOMU MOVIE BOX OTT UI** — cinematic black (#08080C) with neon red (#FF303D) / orange
  (#FF7025) gradients, drifting aurora backdrop, premium glass sticky header with logo + search,
  animated pill category nav and scroll-aware glow, cinematic hero carousel with Ken Burns zoom +
  staggered Watch Now / Details actions, ranked poster rows with hover sheen, and a floating glass
  mobile dock (Home, Movies, TV Shows, Anime, Kids) with neon active glow and safe-area padding.
- **Branding** — official SOMU logo (favicon/app mark) and tagline: **WATCH • STREAM • ENJOY**.
- **Motion & micro-interactions** — animated gradient brand text, pulsing section bars, card
  entrance stagger, scroll-reveal rows (IntersectionObserver with graceful fallback), poster/badge
  hover lift + neon rim glow, button shine sweep, episode/cast pop-in, animated tab switching, and
  full `prefers-reduced-motion` support.
- **Home / category tabs** — hero carousel, poster rows, multi-tab ranking lists, custom rows,
  and "coming soon" lists from the app's `tab-operating` layout. Main tabs: Home, Movies, TV Shows,
  Anime, Kids.
- **Search** — debounced type-ahead suggestions, results grid with "Load more" pagination.
- **Detail page** — backdrop, poster, year/duration/rating/content-rating/type pills, genres,
  synopsis, cast & crew, audio/dub chips (switch language versions), season selector and episode
  grid, "More like this" search link.
- **Premium video player** — custom glass control bar (play/pause, ±10s, gradient seek bar with
  buffered track, time, volume/mute, CC toggle, speed control, fit/fill, PiP, fullscreen), auto-hiding
  controls, buffering spinner, keyboard shortcuts (Space/K, ←/→, ↑/↓, M, F, C), and automatic
  **portrait/Shorts detection**: vertical videos switch to a 9:16 frame with a "Shorts" badge and
  open full screen on first play. Standard 16:9 playback keeps a cinematic frame.
- **Watch page** — MP4 quality buttons (1080p/720p/480p/360p, sorted best first), source info
  (resolution, codec, size), subtitles via WebVTT `<track>`s, previous/next episode navigation,
  season chips and episode strip, manual "Refresh stream" for expired links.
- **Robustness** — server-side visitor-token management and host rotation, TTL caches, same-origin
  proxy so the browser never handles secrets or the video `Referer`, broken-image fallbacks,
  skeletons, error states with retry, empty states.

## How it works

```
browser (same origin)
   │  same-origin JSON + video/subtitle streams
   ▼
Vercel function  api/[...path].js → lib/api.js
   ├─ lib/mbox.js (MovieBoxClient) ──signed mobile BFF──▶ api3..api6.aoneroom.com
   │       └─ visitor token ──────────────────────────────▶ h5-api.aoneroom.com / moviebox01.com
   ├─ /api/stream  ── adds Referer: https://moviebox01.com/detail/<detailPath> ──▶ video CDN
   └─ /api/subtitle ── fetches SRT and converts to WebVTT ─────────────────────▶ subtitle CDN
```

- The **mobile BFF** needs per-request HMAC signatures (`x-client-token`, `x-tr-signature`) plus a
  visitor token from `visitor-login`. That logic lives in `lib/mbox.js`.
- **Playback** uses the web/H5 endpoint `wefeed-h5api-bff/subject/play` (bearer token + browser
  headers) which returns direct MP4/DASH URLs.
- The **video CDN rejects requests without a `moviebox01.com` Referer** (HTTP 429), and a browser
  cannot set `Referer` for a cross-origin `<video>` request. `/api/stream` proxies the request
  with the Referer, forwards `Range` and returns `206 Partial Content`, so seeking works.
- **Thumbnails** (posters, hero banners, backdrops, cast avatars) are routed through `/api/image`,
  a same-origin proxy for `pbcdn`/`pbcdnw` image URLs, so they load reliably even if the phone
  browser cannot reach the image CDN directly. If the proxy fails, the browser retries the original
  CDN URL once and then shows the built-in gradient/initial fallback.
- Stream URLs expire after roughly an hour; the Watch page's **Refresh stream** button re-calls
  `/api/play` and seamlessly swaps the source (keeping position and quality).
- Subtitles are listed by the mobile BFF (`get-ext-captions`) and fetched as SRT; `/api/subtitle`
  converts them to WebVTT for HTML5 `<track>`.

## Project layout

```
moviebox-web/
├── index.html             SPA shell (SOMU MOVIE BOX premium UI)
├── vercel.json            Vercel rewrites + security headers
├── package.json           Node metadata (no dependencies)
├── api/
│   └── [...path].js       Vercel serverless entry for /api/*
├── lib/
│   ├── api.js             API routes + image/stream/subtitle proxies
│   ├── mbox.js            MovieBox client: signing, auth, web play
│   └── transport.js       HTTP(S) client + optional proxy tunnel
├── py/                    Python edition (stdlib only)
│   ├── app.py             Web server + Telegram bot in one process (Render entry)
│   ├── server.py          HTTP server + all /api/* routes
│   ├── bot.py             Telegram bot (long polling / webhook handler)
│   └── mbox.py            MovieBox client (signing, auth, web play)
├── render.yaml            Render Blueprint (free, Singapore, Python)
├── Dockerfile             Container image for any VPS/container host
├── Procfile               web/worker process definitions
├── API_SPEC.md            Extracted API protocol reference
├── README.md              This file
├── test/
│   └── server.js          Local dev harness (mimics Vercel)
└── static/
    ├── style.css          SOMU MOVIE BOX premium dark responsive styling
    ├── logo*.png          Brand marks (full / emblem / 192px)
    └── app.js             Hash-router SPA (vanilla JS, no build step)
```

## Local server API

Useful if you want to build another frontend on top of this server (details in `API_SPEC.md` §7):

| Route | Description |
| --- | --- |
| `GET /api/health` | Status, active host, token length, host list |
| `GET /api/tabs` | Bottom tabs and Home sub-tabs |
| `GET /api/home?tabId=1&page=1` | Home/category rows |
| `GET /api/search?q=Avatar&page=1&perPage=20` | Search results + pager |
| `GET /api/suggest?q=avatar` | Search suggestions |
| `GET /api/detail?id=<subjectId>` | Title detail |
| `GET /api/season?id=<subjectId>` | Seasons and episode counts |
| `GET /api/play?subjectId=<id>&se=&ep=&detailPath=` | Play sources + `detailPath` + `referer` |
| `GET /api/captions?subjectId=<id>&resourceId=<streamId>&episode=0` | Subtitle list (local `/api/subtitle` URLs) |
| `GET /api/subtitle?url=<cdn srt url>` | SRT → WebVTT |
| `GET\|HEAD /api/stream?url=<cdn url>&ref=<referer>` | Range-aware video proxy (needs `moviebox01.com` Referer) |
| `GET /api/image?url=<cdn image url>` | Same-origin thumbnail/poster/backdrop proxy (cached 7 days; falls back to the direct CDN URL in the browser if it fails) |

## Using the client directly (Node)

```js
const { MovieBoxClient, base62DetailPath } = require('./lib/mbox');

(async () => {
  const c = new MovieBoxClient();
  const r = await c.search('Avatar', 1, 5);
  console.log(r.data.items[0].subject.title);

  const sid = '1654274595068805784';
  const play = await c.webPlay(sid, 0, 0, base62DetailPath(sid));
  for (const s of play.data.streams) console.log(s.resolutions, s.format, s.codecName, s.url.slice(0, 80));
})();
```

Useful methods: `ensureToken(force)`, `tabs()`, `homeTab(tabId, page)`,
`search(keyword, page, perPage)`, `searchSuggest(keyword)`, `detail(subjectId)`,
`seasonInfo(subjectId)`, `extCaptions(subjectId, resourceId, episode)`,
`streamCaptions(subjectId, streamId)`, `webPlay(subjectId, se, ep, detailPath)`.

## Telegram bot (optional)

`telegram-bot.js` is a zero-dependency Telegram bot that runs next to the local server (so it uses
the phone's residential IP) and opens the web app as a Telegram Web App for playback.

```bash
# 1. create a bot with @BotFather and copy the token
echo '123456789:AA...' > telegram-token.txt     # gitignored
# 2. run (server must be up: node test/server.js)
node telegram-bot.js
```

Menu: Search · Trending · Movies / TV Shows / Anime / Kids · Categories · Watchlist ·
**Watch Online (Web App)**. Title cards show poster, rating/year/genre/description,
`▶️ Watch Online`, `📥 Download / Quality` (480p/720p/1080p stream links) and `🎬 Preview`.

The Python edition has the same bot in `py/bot.py`, but it calls MovieBox directly (no local HTTP
round-trip) and can run inside the same process as the web server:

```bash
TELEGRAM_BOT_TOKEN=123:abc python3 py/app.py     # web app + bot (Render start command)
```

Webhook mode (optional, for hosts without background workers): send Telegram updates to
`POST /api/telegram`. When `TELEGRAM_BOT_TOKEN` is set the handler requires the
`X-Telegram-Bot-Api-Secret-Token` header to equal `sha256("somu-webhook:" + token).hexdigest()[:40]`
(`py/bot.py:webhook_secret`) — call `setWebhook` with that `secret_token`.

## Routes in the SPA

| Hash route | Page |
| --- | --- |
| `#/home/<tabId>` | Home/category (1 Home, 2 Movies, 5 TV Shows, 8 Anime, 23 Kids, ...) |
| `#/search?q=<query>` | Search results (`#/search` shows the landing state) |
| `#/detail/<subjectId>` | Title detail |
| `#/watch/<subjectId>?se=<season>&ep=<episode>&dp=<detailPath>` | Player (movies use `se=0&ep=0`) |
| `#/bot` | In-built web bot: chat-style search → title card → inline preview + Play |

## Bandwidth split (keeps Render's 5 GB free quota safe)

Render's free Hobby workspace includes only **5 GB/month of outbound bandwidth** (it is traffic,
not disk storage; deleting files does not reset it). Video is by far the biggest consumer — one
480p movie is ~0.6 GB and one 720p movie is ~1.6 GB.

- **Video/audio bytes** are sent to `https://somu-moviebox.vercel.app/api/stream` (the existing
  free Vercel deployment, 100 GB/month). The relay URL is configured by
  `<meta name="stream-relay" content="...">` in `index.html` and by `STREAM_RELAY_URL` for the bot.
  When the app itself runs on that Vercel origin it uses same-origin `/api/stream`.
- **Posters/thumbnails** load directly from the image CDN, with `/api/image` only as an automatic
  fallback on error, so search/browsing uses almost no server bandwidth.
- **Search/suggest JSON** is gzip-compressed on the Python server (about 8–10 KB per search) and
  cached in memory in the browser, so repeating the same search makes no network request.
- **Static files** are gzip-compressed with a 7-day cache; `index.html` stays `no-cache`.
- **Web playback** sets `referrerpolicy="no-referrer"` (and `<meta name="referrer"
  content="no-referrer">`) so the relay accepts the request without requiring a render.com referer.
- The Vercel Hobby function has a 300-second response limit. The player automatically fetches a
  fresh play link and resumes at the current position if the relay stream is cut or stalls.

## Troubleshooting

- **"ServiceNotAvailable" / 440** — the API hosts reject malformed client headers. Ensure
  `x-client-info` is the rich JSON payload and `x-client-status: 0` is present (the bundled client
  already does this). The client rotates hosts automatically.
- **Video won't play / "Playback failed"** — press **Refresh stream** (links expire ~1 hour), or
  reload the episode. The CDN also requires the `moviebox01.com` Referer; always play through
  `/api/stream`, not the raw CDN URL.
- **429 on a stream URL** — you requested the CDN directly without the proxy/Referer.
- **Subtitles missing** — not every title/stream has captions; or the subtitle CDN host was not in
  the allow-list (see `MOVIEBOX_ALLOW_ANY_STREAM_HOST`).
- **Search returns odd fuzzy matches for nonsense queries** — that's the upstream search behavior,
  not a bug.
- **DASH-only or VIP-locked source** — the web client plays MP4 streams only; a DASH-only title or
  a VIP-locked episode will show "No stream available". Other episodes/audio versions may work.

## Notes & limitations

- Uses a visitor token (not a logged-in account). VIP-locked episodes may not be playable.
- MP4 streams only; DASH/HLS sources from the play response are ignored.
- Downloads, novel hub, live TV/sports and profile features are not implemented.
- No persistence/login; token + cache live in memory (and `/tmp` for the token), so each cold
  start performs a fresh `visitor-login`.
- The API is unofficial and may change; host/CDN names and secrets come from this APK version
  (`4.0.03.1020.03`) and might need updating in `lib/mbox.js` later.

## Verification done

- Signed mobile API: `visitor-login`, `bottom-tab`, `tab-operating`, `search`, `search-suggest`,
  `get`, `season-info`, `play-info/v2`, `get-ext-captions` all returned HTTP 200.
- Web play: `h5-api.aoneroom.com/wefeed-h5api-bff/subject/play` returned MP4 streams for
  `Avatar` (480/720/1080) and `Breaking Bad` S1E1 (360/480/720/1080).
- Stream proxy: `GET /api/stream` with `Range: bytes=0-1023` returned `206`, `video/mp4`,
  `Content-Range: bytes 0-1023/1499268646`; `HEAD` works; disallowed hosts are rejected.
- Subtitle proxy: `/api/captions` returned English caption for Breaking Bad; `/api/subtitle`
  returned `WEBVTT`.
- Python edition: `py/server.py` returns the same `/api/*` responses (home, search, detail, season,
  play, image, Range `206` stream); all jsdom suites pass against it, and `py/bot.py` passed an
  end-to-end test against a fake Telegram API (menu, search, photo card, quality links, preview
  upload, categories/trending, watchlist, webhook secret check).
- Frontend: ran the SPA against the live server in jsdom covering home rendering, tab switching,
  ranking chips, suggestions, search + pagination, detail (series + movie), season switching,
  watch page (qualities, caption track, quality switch, refresh stream), and back navigation —
  0 console/runtime errors.
