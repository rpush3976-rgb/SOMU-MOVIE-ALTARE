# -*- coding: utf-8 -*-
"""SOMU MOVIE BOX — single-process entry point (HTTP server + Telegram bot).

Works on any Python host (Render, Railway, Koyeb, Fly, VPS, Docker, phone).

    PORT=10000 python3 py/app.py

Environment variables:
    PORT                     HTTP port (default 8090)
    HOST                     bind address (default 0.0.0.0 when PORT is set, else 127.0.0.1)
    TELEGRAM_BOT_TOKEN       enables the Telegram bot (long polling) in a background thread
    PUBLIC_URL               public origin for Web App / stream links (auto on Altare/Render/Vercel)
    ALTARE_URL               set automatically by Altare -> used when PUBLIC_URL is not set
    RENDER_EXTERNAL_URL      set automatically by Render -> keep-alive pings every 10 min
    SOMU_DISABLE_BOT=1       run only the web server
    TELEGRAM_WEBHOOK=1       do not start polling (use /api/telegram webhook instead)
    KEEPALIVE_INTERVAL       seconds between keep-alive pings (default 600)
    MOVIEBOX_PROXY           optional http(s) CONNECT proxy for upstream calls
"""
import os
import sys
import threading
import time
import urllib.request

HERE = os.path.dirname(os.path.abspath(__file__))
if HERE not in sys.path:
    sys.path.insert(0, HERE)

import server  # noqa: E402
import bot  # noqa: E402


def log(msg):
    print(msg, flush=True)


def _keepalive(base, interval, logger):
    base = base.rstrip('/')
    logger('[keepalive] pinging %s/api/health every %ds' % (base, interval))
    while True:
        time.sleep(interval)
        try:
            req = urllib.request.Request(base + '/api/health', headers={'User-Agent': 'somu-keepalive'})
            with urllib.request.urlopen(req, timeout=30) as resp:
                resp.read(256)
        except Exception as e:
            logger('[keepalive] ping failed: %s' % e)


def main():
    host = os.environ.get('HOST') or ('0.0.0.0' if os.environ.get('PORT') else '127.0.0.1')
    port = int(os.environ.get('PORT') or 8090)
    srv = server.make_server(host, port)

    # --- keep-alive for free hosts that sleep after idle time (Render etc.)
    ka_base = (os.environ.get('KEEPALIVE_URL') or os.environ.get('RENDER_EXTERNAL_URL') or '').strip()
    if not ka_base and os.environ.get('KEEPALIVE') == '1':
        ka_base = (os.environ.get('PUBLIC_URL') or '').strip()
    if ka_base:
        try:
            interval = max(60, int(os.environ.get('KEEPALIVE_INTERVAL') or 600))
        except Exception:
            interval = 600
        threading.Thread(target=_keepalive, args=(ka_base, interval, log), daemon=True, name='keepalive').start()

    # --- Telegram bot (long polling) in the same process
    if os.environ.get('SOMU_DISABLE_BOT') != '1' and os.environ.get('TELEGRAM_WEBHOOK') != '1':
        if bot.get_token():
            threading.Thread(target=bot._run_safe, args=(log,), daemon=True, name='tg-bot').start()
        else:
            log('[bot] TELEGRAM_BOT_TOKEN not set — web app only')

    log('SOMU MOVIE BOX (python) on http://%s:%d (public %s)' % (host, port, bot.public_base()))
    try:
        srv.serve_forever()
    except KeyboardInterrupt:
        pass
    finally:
        bot.stop()
        try:
            srv.server_close()
        except Exception:
            pass


if __name__ == '__main__':
    main()
