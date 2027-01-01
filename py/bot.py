# -*- coding: utf-8 -*-
"""SOMU MOVIE BOX — Telegram bot (pure Python stdlib, port of lib/tgbot.js).

Talks to MovieBox directly through mbox.MovieBoxClient (same process as the
Python server in py/app.py). Can also run standalone:

    TELEGRAM_BOT_TOKEN=123:abc python3 py/bot.py
"""
import json
import os
import re
import sys
import threading
import time
import traceback
import urllib.error
import urllib.parse
import urllib.request
import uuid

HERE = os.path.dirname(os.path.abspath(__file__))
if HERE not in sys.path:
    sys.path.insert(0, HERE)

from mbox import (  # noqa: E402
    MovieBoxClient,
    MboxError,
    UA,
    DETAIL_SITE,
    base62_detail_path,
    request_buffer,
)

MAX_PREVIEW_BYTES = 45 * 1024 * 1024
DEFAULT_STREAM_RELAY = 'https://somu-moviebox.vercel.app'
TAB_NAMES = {1: 'Home', 2: 'Movies', 5: 'TV Shows', 8: 'Anime', 23: 'Kids'}
MEDIA_HOST_SUFFIXES = ('.aoneroom.com', '.hakunaymatata.com', '.inmoviebox.com')
LOCAL = (os.environ.get('LOCAL_API') or 'http://127.0.0.1:8090').rstrip('/')
WATCHLIST_FILE = os.environ.get('TG_WATCHLIST_FILE') or '/tmp/opencode/tg_watchlist.json'

_TOKEN_CACHE = None
_client_obj = None
_home_cache = {}
_stop = threading.Event()
_status = {
    'running': False,
    'username': None,
    'started_at': None,
    'last_poll_at': None,
    'last_error': None,
}
_status_lock = threading.Lock()

# Old @somuxmusicxbot token that was revoked. Hosts (e.g. Render dashboard) may
# still have it in TELEGRAM_BOT_TOKEN; never let that override the fresh token
# committed in telegram-token.txt.
_DEAD_TOKEN_PREFIXES = ('9074924226:',)


def get_status():
    with _status_lock:
        return dict(_status)


def _set_status(**kw):
    with _status_lock:
        _status.update(kw)


def _token_file():
    root = os.path.dirname(HERE)
    for f in (os.path.join(root, 'telegram-token.txt'), '/tmp/opencode/tg_token.txt'):
        try:
            with open(f, 'r', encoding='utf-8') as fh:
                t = fh.read().strip()
            if t:
                return t
        except Exception:
            pass
    return ''


_REAL_TOKEN_RE = re.compile(r'^\d{8,12}:[A-Za-z0-9_-]{30,40}$')


# ---------------------------------------------------------------- token/config
def get_token():
    global _TOKEN_CACHE
    env_t = (os.environ.get('TELEGRAM_BOT_TOKEN') or '').strip()
    # Fake tokens (e.g. TEST_TOKEN in local e2e harnesses) keep priority.
    if env_t and not env_t.startswith(_DEAD_TOKEN_PREFIXES) and not _REAL_TOKEN_RE.match(env_t):
        return env_t
    if _TOKEN_CACHE and _REAL_TOKEN_RE.match(_TOKEN_CACHE):
        return _TOKEN_CACHE
    t = _token_file()
    if t and _REAL_TOKEN_RE.match(t):
        # A real token committed in telegram-token.txt is the source of truth.
        # This prevents a stale/other bot token left in host env vars (Render
        # dashboard etc.) from overriding the latest token.
        _TOKEN_CACHE = t
        return t
    if env_t and not env_t.startswith(_DEAD_TOKEN_PREFIXES):
        return env_t
    if t:
        _TOKEN_CACHE = t
        return t
    return env_t


def tg_api_base():
    return (os.environ.get('TELEGRAM_API_BASE') or 'https://api.telegram.org').rstrip('/')


def webhook_secret(token):
    import hashlib
    return hashlib.sha256(('somu-webhook:' + str(token)).encode('utf-8')).hexdigest()[:40]


def public_base():
    p = (os.environ.get('PUBLIC_URL') or '').strip()
    if p:
        return p.rstrip('/')
    for name in ('ALTARE_URL', 'VERCEL_PROJECT_PRODUCTION_URL', 'VERCEL_URL', 'RENDER_EXTERNAL_URL'):
        v = (os.environ.get(name) or '').strip()
        if v:
            if '://' not in v:
                v = 'https://' + v
            return v.rstrip('/')
    best = None
    for f in ('/tmp/opencode/somu-tunnel.log', '/tmp/opencode/tunnel.log'):
        try:
            st = os.stat(f)
            if best is None or st.st_mtime > best[0]:
                with open(f, 'r', encoding='utf-8', errors='replace') as fh:
                    m = re.search(r'https://[a-z0-9-]+\.trycloudflare\.com', fh.read())
                if m:
                    best = (st.st_mtime, m.group(0))
        except Exception:
            pass
    return best[1] if best else LOCAL


def stream_relay_base():
    """Video bytes relay (default: free Vercel deployment, 100 GB/month) so
    downloads/previews do not consume the Render workspace's 5 GB bandwidth."""
    relay = (os.environ.get('STREAM_RELAY_URL') or DEFAULT_STREAM_RELAY).strip()
    if relay.lower() in ('0', 'off', 'none', 'false'):
        return public_base()
    return relay.rstrip('/') or public_base()


def relay_stream_url(url, referer):
    return '%s/api/stream?url=%s&ref=%s' % (
        stream_relay_base(),
        urllib.parse.quote(str(url or ''), safe=''),
        urllib.parse.quote(str(referer or (DETAIL_SITE + '/')), safe=''),
    )


def download_stream_url(url, referer, filename=''):
    """Direct download link served by OUR host with Content-Disposition: attachment,
    so tapping it in Telegram/browser starts a real (resumable) download instead of
    trying to play a huge MP4 inline."""
    q = 'url=%s&ref=%s&dl=1' % (
        urllib.parse.quote(str(url or ''), safe=''),
        urllib.parse.quote(str(referer or (DETAIL_SITE + '/')), safe=''),
    )
    if filename:
        q += '&name=' + urllib.parse.quote(str(filename), safe='')
    return public_base() + '/api/stream?' + q


def client():
    global _client_obj
    if _client_obj is None:
        _client_obj = MovieBoxClient()
    return _client_obj


def sleep(ms):
    time.sleep(ms / 1000.0)


# ---------------------------------------------------------------- Telegram API
class TgError(Exception):
    def __init__(self, msg, payload=None):
        Exception.__init__(self, msg)
        self.payload = payload or {}


def _tg_http(url, data, content_type, timeout):
    req = urllib.request.Request(url, data=data, method='POST', headers={
        'Content-Type': content_type,
        'Content-Length': str(len(data)),
    })
    try:
        with urllib.request.urlopen(req, timeout=timeout) as resp:
            raw = resp.read()
    except urllib.error.HTTPError as e:
        raw = e.read()
    except Exception as e:
        raise TgError('telegram request failed: ' + str(e))
    try:
        return json.loads(raw.decode('utf-8', errors='replace'))
    except Exception:
        return None


def tg_call(method, params=None):
    token = get_token()
    if not token:
        raise TgError('TELEGRAM_BOT_TOKEN missing')
    url = '%s/bot%s/%s' % (tg_api_base(), token, method)
    body = json.dumps(params or {}, ensure_ascii=False, separators=(',', ':')).encode('utf-8')
    attempt = 0
    while True:
        j = _tg_http(url, body, 'application/json', 45)
        if not isinstance(j, dict):
            if attempt >= 2:
                raise TgError('telegram %s failed' % method)
            attempt += 1
            sleep(1200 * attempt)
            continue
        if not j.get('ok'):
            if j.get('error_code') == 429:
                retry = (j.get('parameters') or {}).get('retry_after') or 1
                sleep((retry + 1) * 1000)
                continue
            raise TgError(j.get('description') or ('telegram %s failed' % method), j)
        return j.get('result')


def tg_upload(method, fields, file_field, buf, filename='file', mime='application/octet-stream'):
    token = get_token()
    if not token:
        raise TgError('TELEGRAM_BOT_TOKEN missing')
    url = '%s/bot%s/%s' % (tg_api_base(), token, method)
    boundary = '----SomuBoundary' + uuid.uuid4().hex
    parts = []
    for k, v in (fields or {}).items():
        if v is None:
            continue
        if not isinstance(v, str):
            v = json.dumps(v, ensure_ascii=False, separators=(',', ':'))
        parts.append(('--%s\r\nContent-Disposition: form-data; name="%s"\r\n\r\n' % (boundary, k)).encode('utf-8'))
        parts.append(str(v).encode('utf-8'))
        parts.append(b'\r\n')
    parts.append(('--%s\r\nContent-Disposition: form-data; name="%s"; filename="%s"\r\nContent-Type: %s\r\n\r\n' % (
        boundary, file_field, filename, mime or 'application/octet-stream')).encode('utf-8'))
    parts.append(buf)
    parts.append(('\r\n--%s--\r\n' % boundary).encode('utf-8'))
    body = b''.join(parts)
    j = _tg_http(url, body, 'multipart/form-data; boundary=' + boundary, 180)
    if not isinstance(j, dict) or not j.get('ok'):
        raise TgError((j or {}).get('description') if isinstance(j, dict) else ('upload HTTP failed',))
    return j.get('result')


# ---------------------------------------------------------------- watchlist
def _load_watchlist():
    try:
        with open(WATCHLIST_FILE, 'r', encoding='utf-8') as fh:
            db = json.load(fh)
        return db if isinstance(db, dict) else {}
    except Exception:
        return {}


def _save_watchlist(db):
    try:
        d = os.path.dirname(WATCHLIST_FILE)
        if d and not os.path.isdir(d):
            os.makedirs(d, exist_ok=True)
        with open(WATCHLIST_FILE + '.tmp', 'w', encoding='utf-8') as fh:
            json.dump(db, fh)
        os.replace(WATCHLIST_FILE + '.tmp', WATCHLIST_FILE)
    except Exception:
        pass


def watchlist_of(chat_id):
    db = _load_watchlist()
    v = db.get(str(chat_id))
    return v if isinstance(v, list) else []


def add_watchlist(chat_id, item):
    db = _load_watchlist()
    key = str(chat_id)
    lst = db.get(key) if isinstance(db.get(key), list) else []
    if not any(str(x.get('id')) == str(item.get('id')) for x in lst if isinstance(x, dict)):
        lst.append(item)
    db[key] = lst[-50:]
    _save_watchlist(db)


# ---------------------------------------------------------------- MovieBox data
def pick_subject(raw):
    if not isinstance(raw, dict):
        return None
    s = raw
    if isinstance(s.get('subject'), dict):
        s = s['subject']
    if not (s.get('subjectId') or s.get('id')):
        return None
    return s


def search_items(q):
    d = client().search(q, 1, 8)
    data = (d or {}).get('data') or {}
    items = data.get('items') or data.get('subjects') or []
    out = []
    for it in items:
        s = pick_subject(it)
        if s:
            out.append(s)
    return out


def get_detail(subject_id):
    d = (client().detail(subject_id) or {}).get('data') or {}
    seasons = []
    try:
        s = client().season_info(subject_id)
        seasons = ((s or {}).get('data') or {}).get('seasons') or []
    except Exception:
        seasons = []
    return d, seasons


def _is_hindi_dub(dub):
    if not isinstance(dub, dict):
        return False
    code = str(dub.get('lanCode') or '').lower()
    name = str(dub.get('lanName') or '').lower()
    return code == 'hi' or 'hindi' in name


def hindi_dub_sid(detail):
    """Return the Hindi-dubbed subjectId for a title unless it is already Hindi."""
    if not isinstance(detail, dict):
        return ''
    sid = str(detail.get('subjectId') or '')
    dubs = [x for x in (detail.get('dubs') or [])
            if isinstance(x, dict) and x.get('subjectId')]
    current = None
    for x in dubs:
        if str(x.get('subjectId')) == sid:
            current = x
            break
    if current is not None:
        if _is_hindi_dub(current):
            return ''
    else:
        langs = [l.strip().lower() for l in str(detail.get('language') or '').split(',')]
        title = str(detail.get('title') or '')
        if 'hindi' in langs or '[hindi]' in title.lower():
            return ''
    for x in dubs:
        xsid = str(x.get('subjectId'))
        if xsid != sid and _is_hindi_dub(x):
            return xsid
    return ''


def home_rows(tab_id):
    hit = _home_cache.get(tab_id)
    if hit and time.time() - hit[0] < 5 * 60:
        return hit[1]
    d = client().home_tab(tab_id, 1)
    items = ((d or {}).get('data') or {}).get('items') or []
    _home_cache[tab_id] = (time.time(), items)
    return items


def play_info(subject_id, se, ep):
    dp = base62_detail_path(subject_id)
    raw = client().web_play(subject_id, se, ep, dp)
    streams = ((raw or {}).get('data') or {}).get('streams') or []
    return streams, (DETAIL_SITE + '/detail/' + dp)


def _media_allowed(url):
    try:
        host = (urllib.parse.urlsplit(url).hostname or '').lower()
    except Exception:
        return False
    if not host:
        return False
    for s in MEDIA_HOST_SUFFIXES:
        bare = s.lstrip('.')
        if host == bare or host.endswith(s):
            return True
    return False


# ---------------------------------------------------------------- formatting
def esc_html(s):
    return str('' if s is None else s).replace('&', '&amp;').replace('<', '&lt;').replace('>', '&gt;')


def fmt_size(n):
    try:
        n = float(n)
    except Exception:
        return ''
    if n != n or n <= 0:
        return ''
    if n >= 1024 ** 3:
        return '%.2f GB' % (n / 1024 ** 3)
    if n >= 1024 ** 2:
        return '%.0f MB' % (n / 1024 ** 2)
    return '%.0f KB' % (n / 1024)


# ---------------------------------------------------------------- keyboards
def subject_buttons(raw_list, limit=12):
    rows = []
    for raw in (raw_list or []):
        s = pick_subject(raw)
        if not s:
            continue
        sid = s.get('subjectId') or s.get('id')
        title = str(s.get('title') or 'Untitled')
        year = str(s.get('releaseDate') or '')[:4]
        icon = '📺' if int(s.get('subjectType') or 0) == 2 else '🎬'
        label = ('%s %s%s' % (icon, title, (' (%s)' % year) if year else ''))[:60]
        rows.append([{'text': label, 'callback_data': 'd:%s' % sid}])
        if len(rows) >= limit:
            break
    return rows


def main_menu_keyboard():
    base = public_base()
    return {'inline_keyboard': [
        [{'text': '🔍 Search', 'callback_data': 'm:search'}, {'text': '🔥 Trending', 'callback_data': 'm:trending'}],
        [{'text': '🎬 Movies', 'callback_data': 't:2'}, {'text': '📺 TV Shows', 'callback_data': 't:5'}],
        [{'text': '⭐ Anime', 'callback_data': 't:8'}, {'text': '🧒 Kids', 'callback_data': 't:23'}],
        [{'text': '🗂 Categories', 'callback_data': 'm:cats'}, {'text': '👁 Watchlist', 'callback_data': 'm:watchlist'}],
        # Plain URL button (not web_app): works in every Telegram client without
        # BotFather domain binding and never gets stuck on an old host.
        [{'text': '🌐 Watch Online', 'url': base + '/#/home/1'}],
    ]}


def welcome_text():
    return (
        '🎬 <b>SOMU MOVIE BOX</b>\n<i>WATCH • STREAM • ENJOY</i>\n\n'
        '✅ <b>Welcome!</b>\n\n'
        '🔍 <b>Smart Search</b> — naam likho, seedha mil jayega\n'
        '📥 <b>HD Download</b> — 480p · 720p · 1080p links\n'
        '▶️ <b>Watch Online</b> — bina download, seedha stream\n'
        '🎞 <b>Multi Audio</b> — Hindi · English · Tamil · Telugu\n'
        '🔥 <b>Trending</b> · 🗂 <b>Categories</b> · 👁 <b>Watchlist</b>\n\n'
        '<b>Fast • Free • 24×7</b>\n👇 Neeche buttons se shuru karo'
    )


def help_text():
    return (
        '🎬 <b>SOMU MOVIE BOX</b>\n\n'
        'Movie/series ka naam likho → results → title par tap → details + play.\n\n'
        'Commands: /start · /menu · /trending · /search <i>naam</i> · /help\n'
        'Web app: niche menu ka <b>🌐 Watch Online</b> button.'
    )


def edit_or_send(chat_id, msg_id, text, keyboard=None):
    if msg_id:
        try:
            params = {'chat_id': chat_id, 'message_id': msg_id, 'text': text, 'parse_mode': 'HTML'}
            if keyboard is not None:
                params['reply_markup'] = keyboard
            tg_call('editMessageText', params)
            return
        except Exception:
            pass
    params = {'chat_id': chat_id, 'text': text, 'parse_mode': 'HTML'}
    if keyboard is not None:
        params['reply_markup'] = keyboard
    tg_call('sendMessage', params)


def _send(chat_id, text, keyboard=None):
    params = {'chat_id': chat_id, 'text': text, 'parse_mode': 'HTML'}
    if keyboard is not None:
        params['reply_markup'] = keyboard
    return tg_call('sendMessage', params)


def _typing(chat_id, action='typing'):
    try:
        tg_call('sendChatAction', {'chat_id': chat_id, 'action': action})
    except Exception:
        pass


# ---------------------------------------------------------------- menus
def show_menu(chat_id, msg_id=None):
    edit_or_send(chat_id, msg_id, welcome_text(), main_menu_keyboard())


def show_cats(chat_id, msg_id=None):
    edit_or_send(chat_id, msg_id, '🗂 <b>Categories</b> — kya dekhna hai?', {'inline_keyboard': [
        [{'text': '🎬 Movies', 'callback_data': 't:2'}, {'text': '📺 TV Shows', 'callback_data': 't:5'}],
        [{'text': '⭐ Anime', 'callback_data': 't:8'}, {'text': '🧒 Kids', 'callback_data': 't:23'}],
        [{'text': '🔥 Trending', 'callback_data': 'm:trending'}],
        [{'text': '🏠 Menu', 'callback_data': 'm:menu'}],
    ]})


def show_tab(chat_id, msg_id, tab_id):
    try:
        items = home_rows(tab_id)
        rows = []
        for i, it in enumerate(items):
            if isinstance(it, dict) and (it.get('subjects') or []):
                label = ('📂 ' + str(it.get('title') or 'Row').strip())[:60]
                rows.append([{'text': label, 'callback_data': 'r:%s:%s' % (tab_id, i)}])
        rows = rows[:11]
        rows.append([{'text': '🔙 Categories', 'callback_data': 'm:cats'}, {'text': '🏠 Menu', 'callback_data': 'm:menu'}])
        label = TAB_NAMES.get(tab_id, 'Tab %s' % tab_id)
        edit_or_send(chat_id, msg_id, '🗂 <b>%s</b> — category chuno:' % esc_html(label), {'inline_keyboard': rows})
    except Exception as e:
        edit_or_send(chat_id, msg_id, '❌ Categories load fail: ' + esc_html(e), {
            'inline_keyboard': [[{'text': '🏠 Menu', 'callback_data': 'm:menu'}]],
        })


def show_row(chat_id, msg_id, tab_id, idx):
    try:
        items = home_rows(tab_id)
        row = items[idx] if 0 <= idx < len(items) else None
        if not row or not (row.get('subjects') or []):
            edit_or_send(chat_id, msg_id, '😕 Is category me kuch nahi mila.', {'inline_keyboard': [[
                {'text': '🔙 Back', 'callback_data': 't:%s' % tab_id},
                {'text': '🏠 Menu', 'callback_data': 'm:menu'},
            ]]})
            return
        rows = subject_buttons(row.get('subjects'), 12)
        rows.append([{'text': '🔙 Back', 'callback_data': 't:%s' % tab_id}, {'text': '🏠 Menu', 'callback_data': 'm:menu'}])
        edit_or_send(chat_id, msg_id, '📂 <b>%s</b>\nTap to open details + play:' % esc_html(str(row.get('title') or '').strip()),
                     {'inline_keyboard': rows})
    except Exception as e:
        edit_or_send(chat_id, msg_id, '❌ Load fail: ' + esc_html(e), {
            'inline_keyboard': [[{'text': '🏠 Menu', 'callback_data': 'm:menu'}]],
        })


def show_trending(chat_id, msg_id=None):
    try:
        items = home_rows(1)
        with_subs = [it for it in items if isinstance(it, dict) and (it.get('subjects') or [])]
        row = None
        for it in with_subs:
            if re.search(r'trending', str(it.get('title') or ''), re.I):
                row = it
                break
        if row is None and with_subs:
            row = with_subs[0]
        subs = row.get('subjects') if row else []
        rows = subject_buttons(subs, 12)
        rows.append([{'text': '🔍 New Search', 'callback_data': 'm:search'}, {'text': '🏠 Menu', 'callback_data': 'm:menu'}])
        edit_or_send(chat_id, msg_id, '🔥 <b>%s</b>' % esc_html(str((row or {}).get('title') or 'Trending').strip()),
                     {'inline_keyboard': rows})
    except Exception as e:
        edit_or_send(chat_id, msg_id, '❌ Trending load fail: ' + esc_html(e), {
            'inline_keyboard': [[{'text': '🏠 Menu', 'callback_data': 'm:menu'}]],
        })


def show_watchlist(chat_id, msg_id=None):
    lst = watchlist_of(chat_id)
    if not lst:
        edit_or_send(chat_id, msg_id,
                     '👁 <b>Watchlist</b>\n\nAbhi khali hai — kisi title ka detail kholo aur ➕ Watchlist dabao.',
                     {'inline_keyboard': [[{'text': '🏠 Menu', 'callback_data': 'm:menu'}]]})
        return
    rows = []
    for x in lst:
        label = ('🎬 ' + str(x.get('title') or x.get('id')))[:60]
        rows.append([{'text': label, 'callback_data': 'd:%s' % x.get('id')}])
    rows.append([{'text': '🏠 Menu', 'callback_data': 'm:menu'}])
    edit_or_send(chat_id, msg_id, '👁 <b>Watchlist</b> — tap to open:', {'inline_keyboard': rows})


# ---------------------------------------------------------------- flows
def on_search(chat_id, q):
    _typing(chat_id)
    try:
        items = search_items(q)
    except Exception as e:
        _send(chat_id, '❌ Search fail: ' + esc_html(e))
        return
    if not items:
        _send(chat_id, '😕 Kuch nahi mila "<b>%s</b>" ke liye.\nDoosra naam try karo ya /start dabao.' % esc_html(q))
        return
    rows = subject_buttons(items, 8)
    rows.append([{'text': '🔍 New Search', 'callback_data': 'm:search'}, {'text': '🏠 Menu', 'callback_data': 'm:menu'}])
    _send(chat_id, '🔍 <b>%s</b> — results:\nKisi title par tap karo (details + play).' % esc_html(q),
          {'inline_keyboard': rows})


TRAILER_PROMO_MARKERS = ('80da52722ee7de7a4303290af6783424',)


def is_promo_video(url, size=None, duration=None):
    """MovieBox replaced most trailers with a 23s \"app update\" notice clip."""
    u = str(url or '')
    if any(m in u for m in TRAILER_PROMO_MARKERS):
        return True
    try:
        sz = int(size or 0)
    except Exception:
        sz = 0
    try:
        du = float(duration or 0)
    except Exception:
        du = 0
    if sz == 824720 and (du <= 0 or du <= 35):
        return True
    return False


def genuine_trailer(d):
    """Return a real trailer URL, or None if it is the upgrade notice clip."""
    trailer = (d or {}).get('trailer') or {}
    v = trailer.get('VideoAddress') if isinstance(trailer, dict) else None
    meta = v if isinstance(v, dict) else {}
    url = (v or {}).get('url') if isinstance(v, dict) else None
    if not url:
        pre = (d or {}).get('preVideoAddress')
        if isinstance(pre, list) and pre and isinstance(pre[0], dict):
            url = pre[0].get('url')
            meta = pre[0]
    if not url:
        return None
    if is_promo_video(url, meta.get('size'), meta.get('duration')):
        return None
    return url


def on_detail(chat_id, subject_id, prefer_hindi=True):
    try:
        d, seasons = get_detail(subject_id)
    except Exception as e:
        _send(chat_id, '❌ Detail fail: ' + esc_html(e))
        return

    # Default to the Hindi-dubbed version when MovieBox has one (unless the
    # user explicitly tapped a specific language button).
    if prefer_hindi:
        try:
            hs = hindi_dub_sid(d)
            if hs and hs != str(subject_id):
                subject_id = hs
                d, seasons = get_detail(subject_id)
        except Exception:
            pass

    usable = [s for s in (seasons or []) if isinstance(s, dict) and int(s.get('maxEp') or 0) > 0]
    is_series = int(d.get('subjectType') or 0) == 2 or len(usable) > 0
    se, ep = 0, 0
    if is_series and usable:
        se = usable[0].get('se')
        se = 1 if se is None else se
        ep = 1

    year = str(d.get('releaseDate') or '')[:4]
    metas = ' · '.join([x for x in [
        ('⭐ %s' % d.get('imdbRatingValue')) if d.get('imdbRatingValue') else '',
        year,
        str(d.get('duration') or ''),
        str(d.get('contentRating') or ''),
    ] if x])
    desc = re.sub(r'\s+', ' ', str(d.get('description') or '')).strip()[:330]
    lines = ['<b>%s</b>' % esc_html(d.get('title') or 'Untitled')]
    if metas:
        lines.append(metas)
    if d.get('genre'):
        lines.append('🏷 ' + esc_html(d.get('genre')))
    lines.append(('📺 TV Series' + (' · %d seasons' % len(usable) if usable else '')) if is_series else '🎬 Movie')
    if desc:
        lines.append('')
        lines.append(esc_html(desc))
    caption = '\n'.join(lines)[:1024]

    watch_url = '%s/#/watch/%s?se=%s&ep=%s' % (public_base(), urllib.parse.quote(str(subject_id), safe=''), se, ep)
    trailer_url = genuine_trailer(d)
    rows = []
    if trailer_url:
        rows.append([{'text': '🎬 Preview', 'callback_data': 'p:%s' % subject_id}])
    rows.append([{'text': '▶️ Watch Online', 'url': watch_url}])
    rows.append([{'text': '📥 Download / Quality', 'callback_data': 'dl:%s:x' % subject_id},
                 {'text': '➕ Watchlist', 'callback_data': 'wl:%s' % subject_id}])
    dubs = [x for x in (d.get('dubs') or []) if isinstance(x, dict) and x.get('subjectId')]
    if len(dubs) > 1:
        audio_btns = []
        for dub in dubs[:8]:
            dsid = str(dub.get('subjectId'))
            label = str(dub.get('lanName') or dub.get('lanCode') or 'Audio').strip()[:24]
            active = dsid == str(subject_id)
            audio_btns.append({'text': (('✅ ' if active else '🔊 ') + label)[:60],
                               'callback_data': 'd:%s:x' % dsid})
        for i in range(0, len(audio_btns), 2):
            rows.append(audio_btns[i:i + 2])
    rows.append([{'text': '🔍 New Search', 'callback_data': 'm:search'}, {'text': '🏠 Menu', 'callback_data': 'm:menu'}])
    markup = {'inline_keyboard': rows}

    cover = d.get('cover')
    if isinstance(cover, dict):
        cover = cover.get('url')
    sent = False
    if cover:
        try:
            r = request_buffer(cover, method='GET', headers={
                'User-Agent': UA,
                'Referer': DETAIL_SITE + '/',
                'Accept': 'image/avif,image/webp,image/apng,image/*,*/*;q=0.8',
                'Accept-Encoding': 'identity',
            }, timeout=60, max_redirects=2)
            ctype = str(r.headers.get('content-type') or '').lower()
            if r.status == 200 and (ctype.startswith('image/') or ctype in ('', 'application/octet-stream')):
                tg_upload('sendPhoto', {
                    'chat_id': chat_id,
                    'caption': caption,
                    'parse_mode': 'HTML',
                    'reply_markup': markup,
                }, 'photo', r.body, 'cover.jpg', 'image/jpeg')
                sent = True
        except Exception as e:
            sys.stderr.write('[bot] photo failed: %s\n' % e)
    if not sent:
        _send(chat_id, caption, markup)


def on_preview(chat_id, subject_id):
    _typing(chat_id, 'upload_video')
    try:
        d = (client().detail(subject_id) or {}).get('data') or {}
    except Exception as e:
        _send(chat_id, '❌ Preview fail: ' + esc_html(e))
        return
    url = genuine_trailer(d)
    if not url:
        _send(chat_id, 'Is title ka official preview available nahi hai.')
        return
    if not _media_allowed(url):
        _send(chat_id, 'Preview URL allowed host nahi hai.')
        return
    caption = ('▶️ ' + esc_html(d.get('title') or ''))[:1024]
    # Prefer letting Telegram fetch the preview through the relay: Render then
    # sends only a tiny API request instead of uploading the whole video.
    try:
        tg_call('sendVideo', {
            'chat_id': chat_id,
            'video': relay_stream_url(url, DETAIL_SITE + '/'),
            'caption': caption,
            'parse_mode': 'HTML',
            'supports_streaming': True,
        })
        return
    except Exception:
        pass
    try:
        r = request_buffer(url, method='GET', headers={
            'User-Agent': UA,
            'Referer': DETAIL_SITE + '/',
            'Accept': '*/*',
            'Accept-Encoding': 'identity',
        }, timeout=120, max_redirects=2)
        if r.status != 200:
            raise MboxError('stream HTTP %d' % r.status)
        buf = r.body
        if len(buf) > MAX_PREVIEW_BYTES:
            raise MboxError('preview too large for Telegram')
        tg_upload('sendVideo', {
            'chat_id': chat_id,
            'caption': caption,
            'parse_mode': 'HTML',
            'supports_streaming': 'true',
        }, 'video', buf, 'preview.mp4', 'video/mp4')
    except Exception as e:
        _send(chat_id, '❌ Preview bhejne me dikkat: ' + esc_html(e))


def on_download(chat_id, subject_id, prefer_hindi=True):
    _typing(chat_id)
    try:
        d, seasons = get_detail(subject_id)
        # Download links also default to the Hindi-dubbed version when available.
        if prefer_hindi:
            hs = hindi_dub_sid(d)
            if hs and hs != str(subject_id):
                subject_id = hs
                d, seasons = get_detail(subject_id)
        usable = [s for s in (seasons or []) if isinstance(s, dict) and int(s.get('maxEp') or 0) > 0]
        is_series = int(d.get('subjectType') or 0) == 2 or len(usable) > 0
        se, ep = 0, 0
        if is_series and usable:
            se = usable[0].get('se')
            se = 1 if se is None else se
            ep = 1
        streams, referer = play_info(subject_id, se, ep)
        if not streams:
            _send(chat_id, '❌ Is episode ke liye koi stream nahi mila.')
            return
        title = str(d.get('title') or 'Title') + ((' · S%s E%s' % (se, ep)) if (is_series and usable) else '')
        watch_url = '%s/#/watch/%s?se=%s&ep=%s' % (
            public_base(), urllib.parse.quote(str(subject_id), safe=''), se, ep)
        rows = [[{'text': '▶️ Watch Online', 'url': watch_url}]]
        for s in streams:
            res = str(s.get('resolutions') or '').split(',')[0].strip()
            label = ('%sp %s%s' % (
                res if res else 'Auto',
                s.get('codecName') or s.get('format') or '',
                (' · ' + fmt_size(s.get('size'))) if s.get('size') else '',
            )).strip()
            safe_name = re.sub(r'[^A-Za-z0-9._ -]+', ' ', title).strip().replace(' ', '_')[:70] or 'video'
            fname = '%s_%s.mp4' % (safe_name, (res or 'auto'))
            url = download_stream_url(s.get('url'), referer, fname)
            rows.append([{'text': ('📥 ' + label)[:60], 'url': url}])
        rows.append([{'text': '🏠 Menu', 'callback_data': 'm:menu'}])
        _send(chat_id, '📥 <b>%s</b>\nQuality links (tap to download):' % esc_html(title),
              {'inline_keyboard': rows})
    except Exception as e:
        _send(chat_id, '❌ Download links fail: ' + esc_html(e))


def on_watchlist_add(chat_id, subject_id):
    try:
        d = (client().detail(subject_id) or {}).get('data') or {}
        add_watchlist(chat_id, {'id': str(subject_id), 'title': d.get('title') or ('#' + str(subject_id))})
    except Exception:
        add_watchlist(chat_id, {'id': str(subject_id), 'title': '#' + str(subject_id)})


# ---------------------------------------------------------------- updates
def handle_update(upd):
    if not isinstance(upd, dict):
        return
    if upd.get('message'):
        m = upd['message']
        chat_id = (m.get('chat') or {}).get('id')
        text = (m.get('text') or '').strip()
        if not chat_id or not text:
            return
        if text == '/menu' or text.startswith('/start'):
            return show_menu(chat_id, None)
        if text == '/help':
            return _send(chat_id, help_text())
        if text == '/trending':
            return show_trending(chat_id, None)
        if text.startswith('/search'):
            q = text[7:].strip()
            if not q:
                return _send(chat_id, '🔍 Movie ya series ka naam likho — jaise /search Avatar')
            return on_search(chat_id, q)
        return on_search(chat_id, text[:120])

    if upd.get('callback_query'):
        cq = upd['callback_query']
        msg = cq.get('message') or {}
        chat_id = (msg.get('chat') or {}).get('id')
        msg_id = msg.get('message_id')
        data = cq.get('data') or ''
        parts = data.split(':')
        act = parts[0] if parts else ''
        toast_text = ''
        if act == 'wl' and len(parts) > 1:
            try:
                on_watchlist_add(chat_id, parts[1])
            except Exception:
                pass
            toast_text = '✅ Watchlist me add ho gaya'
        try:
            tg_call('answerCallbackQuery', {'callback_query_id': cq.get('id'), 'text': toast_text})
        except Exception:
            pass
        if not chat_id:
            return
        if act == 'm':
            sub = parts[1] if len(parts) > 1 else ''
            if sub == 'menu':
                return show_menu(chat_id, msg_id)
            if sub == 'search':
                return _send(chat_id, '🔍 Movie ya series ka naam likho…')
            if sub == 'trending':
                return show_trending(chat_id, msg_id)
            if sub == 'cats':
                return show_cats(chat_id, msg_id)
            if sub == 'watchlist':
                return show_watchlist(chat_id, msg_id)
            return
        if act == 't' and len(parts) > 1:
            return show_tab(chat_id, msg_id, int(parts[1]))
        if act == 'r' and len(parts) > 2:
            return show_row(chat_id, msg_id, int(parts[1]), int(parts[2]))
        if act == 'd' and len(parts) > 1:
            return on_detail(chat_id, parts[1], prefer_hindi=(len(parts) == 2))
        if act == 'p' and len(parts) > 1:
            return on_preview(chat_id, parts[1])
        if act == 'dl' and len(parts) > 1:
            return on_download(chat_id, parts[1], prefer_hindi=(len(parts) == 2))


# ---------------------------------------------------------------- polling loop
def poll_forever(log=print):
    if not get_token():
        raise RuntimeError('TELEGRAM_BOT_TOKEN missing')
    _set_status(running=False, started_at=time.time(), last_error=None)
    try:
        # Polling mode needs no webhook; clear any leftover webhook so Telegram
        # does not reject getUpdates with 409 Conflict.
        tg_call('deleteWebhook', {'drop_pending_updates': False})
    except Exception:
        pass
    me = tg_call('getMe')
    username = (me or {}).get('username')
    _set_status(running=True, username=username, last_error=None)
    log('[bot] @%s ready (public %s)' % (username, public_base()))
    try:
        tg_call('setMyCommands', {'commands': [
            {'command': 'start', 'description': 'Start / Main menu'},
            {'command': 'search', 'description': 'Search movies & series'},
            {'command': 'trending', 'description': 'Trending now'},
            {'command': 'menu', 'description': 'Main menu'},
            {'command': 'help', 'description': 'Help'},
        ]})
    except Exception:
        pass
    # Point the persistent chat menu button at THIS host (otherwise it may still
    # open an old Render URL that says "Service suspended by owner"). A web_app
    # menu button needs BotFather domain binding, so fall back to the default
    # commands button if Telegram rejects it.
    try:
        tg_call('setChatMenuButton', {'menu_button': {
            'type': 'web_app',
            'text': 'Watch Online',
            'web_app': {'url': public_base() + '/#/home/1'},
        }})
    except Exception as e:
        log('[bot] web_app menu button failed (%s); resetting to default' % e)
        try:
            tg_call('setChatMenuButton', {'menu_button': {'type': 'default'}})
        except Exception as e2:
            log('[bot] menu button reset failed: %s' % e2)
    offset = 0
    while not _stop.is_set():
        try:
            updates = tg_call('getUpdates', {
                'offset': offset,
                'timeout': 25,
                'allowed_updates': ['message', 'callback_query'],
            })
            _set_status(last_poll_at=time.time(), last_error=None, running=True)
            for u in updates or []:
                if isinstance(u, dict):
                    offset = int(u.get('update_id') or 0) + 1
                    try:
                        handle_update(u)
                    except Exception as e:
                        log('[bot] update error: %s' % e)
        except Exception as e:
            _set_status(last_error=str(e))
            log('[bot] poll error: %s' % e)
            if _stop.wait(3):
                break


def start_background(log=print):
    t = threading.Thread(target=_run_safe, args=(log,), daemon=True, name='tg-bot')
    t.start()
    return t


def _run_safe(log):
    try:
        poll_forever(log)
    except Exception as e:
        _set_status(running=False, last_error=str(e))
        log('[bot] fatal: %s' % e)


def stop():
    _stop.set()
    _set_status(running=False)


def main():
    token = get_token()
    if not token:
        sys.stderr.write('TELEGRAM_BOT_TOKEN missing (env, ./telegram-token.txt or /tmp/opencode/tg_token.txt)\n')
        sys.exit(1)
    try:
        poll_forever()
    except KeyboardInterrupt:
        pass


if __name__ == '__main__':
    main()
