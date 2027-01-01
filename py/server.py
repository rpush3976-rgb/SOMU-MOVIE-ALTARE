# -*- coding: utf-8 -*-
"""SOMU MOVIE BOX — Python stdlib HTTP server (port of the Node/Vercel edition).

Serves the SPA + all /api/* routes. Run directly:

    python3 py/server.py            # 127.0.0.1:8090
    PORT=10000 python3 py/server.py # 0.0.0.0 (Render/Railway/Koyeb style)
"""
import gzip
import json
import os
import re
import socket
import sys
import threading
import time
import traceback
import urllib.parse
from concurrent.futures import ThreadPoolExecutor, as_completed
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

HERE = os.path.dirname(os.path.abspath(__file__))
if HERE not in sys.path:
    sys.path.insert(0, HERE)

from mbox import (  # noqa: E402
    MovieBoxClient,
    MboxError,
    UA,
    DETAIL_SITE,
    base62_detail_path,
    follow,
    request_buffer,
)

ROOT = os.path.dirname(HERE)  # repo root (index.html, static/, logo.png)
STREAM_HOST_SUFFIXES = ['.aoneroom.com', '.hakunaymatata.com', '.inmoviebox.com']
IMAGE_HOST_SUFFIXES = ['.aoneroom.com']
DEFAULT_STREAM_RELAY = 'https://somu-moviebox.vercel.app'

MIME = {
    '.html': 'text/html; charset=utf-8',
    '.js': 'text/javascript; charset=utf-8',
    '.css': 'text/css; charset=utf-8',
    '.png': 'image/png',
    '.jpg': 'image/jpeg',
    '.jpeg': 'image/jpeg',
    '.webp': 'image/webp',
    '.svg': 'image/svg+xml',
    '.json': 'application/json; charset=utf-8',
    '.ico': 'image/x-icon',
    '.txt': 'text/plain; charset=utf-8',
}


class BadArg(Exception):
    pass


def env(name, dflt):
    v = os.environ.get(name)
    return dflt if v is None or v == '' else v


def host_of(raw):
    try:
        return (urllib.parse.urlsplit(raw).hostname or '').lower()
    except Exception:
        return ''


def host_allowed(hostname, suffixes):
    if not hostname:
        return False
    if env('MOVIEBOX_ALLOW_ANY_STREAM_HOST', '0') == '1':
        return True
    hostname = hostname.lower().rstrip('.')
    for s in suffixes:
        bare = s.lstrip('.').lower()
        if hostname == bare or hostname.endswith(s.lower()):
            return True
    return False


def safe_http_url(raw, suffixes):
    raw = str(raw or '').strip()
    if not raw:
        raise BadArg('missing url')
    try:
        u = urllib.parse.urlsplit(raw)
    except Exception:
        raise BadArg('invalid url')
    if u.scheme not in ('http', 'https') or not u.hostname:
        raise BadArg('invalid url')
    if not host_allowed(u.hostname, suffixes):
        raise BadArg('host not allowed')
    return raw


def download_filename(raw):
    name = re.sub(r'[^A-Za-z0-9._ -]+', ' ', str(raw or '')).strip().replace(' ', '_')
    name = name.strip('._-')[:90]
    if not name:
        name = 'video'
    if not name.lower().endswith('.mp4'):
        name += '.mp4'
    return name


def safe_referer(raw):
    dflt = DETAIL_SITE + '/'
    raw = str(raw or '').strip()
    if not raw:
        return dflt
    h = host_of(raw)
    try:
        proto = urllib.parse.urlsplit(raw).scheme
    except Exception:
        proto = ''
    if proto == 'https' and (h == 'moviebox01.com' or h.endswith('.moviebox01.com')):
        return raw
    return dflt


def same_origin_ok(headers):
    if env('MOVIEBOX_PROTECT', '1') != '1':
        return True
    origin = str(headers.get('Origin') or '').strip()
    referer = str(headers.get('Referer') or '').strip()
    source = origin or referer
    if not source:
        return True
    src_host = host_of(source)
    req_host = str(headers.get('Host') or 'localhost').split(':')[0].lower()
    allowed = [req_host, '127.0.0.1', 'localhost']
    extra = str(env('MOVIEBOX_ALLOWED_ORIGINS', '')).strip()
    if extra:
        for item in extra.split(','):
            item = item.strip()
            if not item:
                continue
            if '://' not in item:
                item = 'https://' + item
            h = host_of(item)
            if h:
                allowed.append(h)
    return src_host != '' and src_host in allowed


# ---------------------------------------------------------------- TTL cache
_cache = {}
_cache_lock = threading.Lock()


def cache_get(key, ttl):
    now = time.time()
    with _cache_lock:
        e = _cache.get(key)
        if not e:
            return None
        if e['exp'] < now:
            _cache.pop(key, None)
            return None
        return e['val']


def cache_set(key, val, ttl):
    with _cache_lock:
        if len(_cache) > 600:
            first = next(iter(_cache), None)
            if first is not None:
                _cache.pop(first, None)
        _cache[key] = {'exp': time.time() + ttl, 'val': val}


def cache_get_or_set(key, ttl, fn):
    v = cache_get(key, ttl)
    if v is not None:
        return v
    nv = fn()
    cache_set(key, nv, ttl)
    return nv


# ---------------------------------------------------------------- arg parsing
def int_arg(q, name, dflt, lo=None, hi=None):
    raw = q.get(name)
    if raw is None:
        raw = ''
    v = dflt
    if raw != '':
        try:
            f = float(raw)
            if f == f and f not in (float('inf'), float('-inf')):
                v = int(f)
        except Exception:
            v = dflt
    if lo is not None:
        v = max(lo, v)
    if hi is not None:
        v = min(hi, v)
    return v


def required_subject_id(q):
    sid = str(q.get('subjectId') or q.get('id') or '').strip()
    if not re.match(r'^[0-9]{1,25}$', sid):
        raise BadArg('subjectId must be a numeric id')
    return sid


client = MovieBoxClient()

# ---------------------------------------------------------------- Hindi home layout
SOUTH_LANGS = ('Telugu', 'Tamil', 'Malayalam', 'Kannada')


def _slim_subject(it):
    if not isinstance(it, dict) or not it.get('subjectId'):
        return None
    genre = str(it.get('genre') or '')
    if 'erotic' in genre.lower() or 'hentai' in genre.lower():
        return None
    title = str(it.get('title') or '')
    corner = it.get('corner') or ('Hindi' if 'hindi' in title.lower() else '')
    return {
        'subjectId': str(it.get('subjectId')),
        'title': title,
        'subjectType': it.get('subjectType'),
        'releaseDate': it.get('releaseDate') or '',
        'genre': genre,
        'language': it.get('language') or '',
        'countryName': it.get('countryName') or '',
        'corner': corner,
        'imdbRatingValue': it.get('imdbRatingValue'),
        'cover': it.get('cover'),
        'hasResource': it.get('hasResource', True),
    }


_HOME_DIAG = {}


def _browse_fresh(name, pages=(1,), min_items=12, **params):
    """Fetch a catalogue row, retrying when the upstream returns a short page
    (MovieBox sometimes throttles a burst of calls and returns partial pages)."""
    best = []
    tries = []
    last_err = ''
    for attempt in range(4):
        counts = []
        try:
            got = []
            for p in pages:
                r = client.browse(page=p, per_page=20, **params)
                xs = (r.get('data') or {}).get('items') or []
                counts.append(len(xs))
                got.extend(xs)
                if not xs:
                    break
            slim = []
            for it in got:
                s = _slim_subject(it)
                if s:
                    slim.append(s)
            tries.append({'c': counts, 'n': len(slim)})
            if len(slim) > len(best):
                best = slim
            if len(slim) >= min_items:
                _HOME_DIAG[name] = {'n': len(slim), 'tries': tries}
                return slim
        except Exception as e:
            last_err = str(e)[:140]
            tries.append({'c': counts, 'err': last_err})
        time.sleep(0.6 + attempt * 0.8)
    _HOME_DIAG[name] = {'n': len(best), 'tries': tries, 'err': last_err}
    return best


def build_hindi_home():
    """Home layout: Indian rows + out-of-India rows, all in Hindi audio."""
    try:
        client.ensure_token(False)
    except Exception:
        pass
    jobs = {
        'trending': lambda: _browse_fresh('trending', (1,), 12, subject_type=1, classify='Hindi dub', sort='Hottest'),
        'drama': lambda: _browse_fresh('drama', (1,), 12, subject_type=2, country='India', classify='Hindi dub', sort='Hottest'),
        'india': lambda: _browse_fresh('india', (1,), 12, subject_type=1, country='India', classify='Hindi dub', sort='Hottest'),
        'series': lambda: _browse_fresh('series', (1,), 12, subject_type=2, country='United States', classify='Hindi dub', sort='Hottest'),
        'hollywood': lambda: _browse_fresh('hollywood', (1,), 12, subject_type=1, country='United States', classify='Hindi dub', sort='Hottest'),
        'anime': lambda: _browse_fresh('anime', (1,), 10, subject_type=0, genre='Anime', classify='Hindi dub', sort='Hottest'),
        'kdrama': lambda: _browse_fresh('kdrama', (1,), 12, subject_type=2, country='Korea', classify='Hindi dub', sort='Hottest'),
        'latest': lambda: _browse_fresh('latest', (1,), 10, subject_type=1, classify='Hindi dub', sort='Latest'),
    }
    _HOME_DIAG.clear()
    res = {}
    with ThreadPoolExecutor(max_workers=2) as ex:
        futs = {ex.submit(fn): name for name, fn in jobs.items()}
        for fut in as_completed(futs):
            name = futs[fut]
            try:
                res[name] = fut.result()
            except Exception:
                res[name] = []

    def langs(it):
        return set(x.strip() for x in str(it.get('language') or '').split(',') if x.strip())

    def is_south(it):
        return any(l in SOUTH_LANGS for l in langs(it))

    def dedupe(items, limit=20):
        seen = set()
        out = []
        for it in items or []:
            sid = str(it.get('subjectId') or '')
            if not sid or sid in seen:
                continue
            seen.add(sid)
            out.append(it)
            if len(out) >= limit:
                break
        return out

    rows = []

    def add(title, items):
        items = dedupe(items, 20)
        if items:
            rows.append({'type': 'SUBJECTS_MOVIE', 'title': title, 'subjects': items})

    add('Trending in Hindi', res.get('trending'))
    add('Indian Drama', res.get('drama'))
    india = res.get('india') or []
    add('South Indian', [x for x in india if is_south(x)])
    add('Bollywood', [x for x in india if 'Hindi' in langs(x) and not is_south(x)])
    add('Hollywood in Hindi', res.get('hollywood'))
    add('Hollywood Series in Hindi', res.get('series'))
    add('Top Anime', [x for x in (res.get('anime') or [])
                      if 'anime' in str(x.get('genre') or '').lower() or x.get('countryName') == 'Japan'])
    add('K-Drama in Hindi', res.get('kdrama'))
    add('Latest Hindi Dubbed', res.get('latest'))

    if not rows:
        raise MboxError('Hindi home returned no rows')

    items = []
    banners = []
    for it in (res.get('trending') or [])[:5]:
        cover = it.get('cover')
        if not isinstance(cover, dict) or not cover.get('url'):
            continue
        banners.append({
            'image': cover,
            'content': it.get('title') or '',
            'subjectId': it.get('subjectId') or '0',
            'hasResource': it.get('hasResource', True),
            'subject': {
                'subjectId': it.get('subjectId'),
                'title': it.get('title'),
                'subjectType': it.get('subjectType'),
                'releaseDate': it.get('releaseDate'),
                'genre': it.get('genre'),
                'imdbRatingValue': it.get('imdbRatingValue'),
                'cover': cover,
            },
        })
    if banners:
        items.append({'type': 'BANNER', 'title': 'Featured in Hindi',
                      'banner': {'banners': banners, 'autoPlay': True, 'interval': 6, 'style': 1}})
    items.extend(rows)
    return {'code': 0, 'message': 'ok', 'data': {
        'tabId': 1, 'items': items, 'version': 'hindi-home-2',
        'diag': {k: v for k, v in _HOME_DIAG.items()},
    }}


def sleep(ms):
    time.sleep(ms / 1000.0)


class Handler(BaseHTTPRequestHandler):
    protocol_version = 'HTTP/1.1'
    server_version = 'SomuMovieBox/2.0'
    sys_version = ''

    def log_message(self, fmt, *args):  # quieter logging
        try:
            sys.stderr.write('[http] %s %s\n' % (self.address_string(), fmt % args))
        except Exception:
            pass

    # ---- low-level response helpers
    def _harden(self):
        self.send_header('X-Content-Type-Options', 'nosniff')
        self.send_header('X-Frame-Options', 'SAMEORIGIN')
        self.send_header('Referrer-Policy', 'strict-origin-when-cross-origin')
        self.send_header('Permissions-Policy', 'camera=(), microphone=(), geolocation=()')
        self.send_header('X-Robots-Tag', 'noindex, nofollow')

    def _send_bytes(self, status, content_type, body=None, extra=None, cache='no-store'):
        try:
            self.send_response(status)
            if content_type:
                self.send_header('Content-Type', content_type)
            if cache is not None:
                self.send_header('Cache-Control', cache)
            self._harden()
            for k, v in (extra or {}).items():
                self.send_header(k, str(v))
            if body is not None:
                self.send_header('Content-Length', str(len(body)))
            elif status not in (204, 304):
                self.send_header('Content-Length', '0')
            self.end_headers()
            if body and self.command != 'HEAD':
                self.wfile.write(body)
        except (BrokenPipeError, ConnectionResetError, OSError):
            self.close_connection = True

    def _accepts_gzip(self):
        return 'gzip' in str(self.headers.get('Accept-Encoding') or '').lower()

    def send_json(self, data, status=200):
        body = json.dumps(data, ensure_ascii=False, separators=(',', ':')).encode('utf-8')
        extra = None
        if len(body) >= 512 and self._accepts_gzip():
            body = gzip.compress(body, compresslevel=5)
            extra = {'Content-Encoding': 'gzip', 'Vary': 'Accept-Encoding'}
        self._send_bytes(status, 'application/json; charset=utf-8', body, extra=extra)

    def err_json(self, msg, status=502):
        self.send_json({'error': msg}, status)

    def read_body(self):
        try:
            length = int(self.headers.get('Content-Length') or 0)
        except Exception:
            length = 0
        if length <= 0:
            return b''
        if length > 2 * 1024 * 1024:
            return b''
        return self.rfile.read(length)

    # ---- HTTP verbs
    def do_GET(self):
        self.route()

    def do_HEAD(self):
        self.route()

    def do_POST(self):
        self.route()

    def do_OPTIONS(self):
        self.route()

    # ---- router
    def route(self):
        try:
            parsed = urllib.parse.urlsplit(self.path)
        except Exception:
            return self.err_json('bad request', 400)
        pathname = parsed.path or '/'
        if pathname == '/api' or pathname.startswith('/api/'):
            return self.handle_api(parsed)
        if self.command not in ('GET', 'HEAD'):
            return self.err_json('not found', 404)
        return self.serve_static(pathname)

    # ---- /api/*
    def handle_api(self, parsed):
        pathname = parsed.path[len('/api'):].rstrip('/') or '/health'
        q = urllib.parse.parse_qs(parsed.query, keep_blank_values=True)
        q = {k: v[0] if v else '' for k, v in q.items()}
        method = self.command.upper()

        if not same_origin_ok(self.headers):
            return self.err_json('Forbidden', 403)

        if method == 'OPTIONS':
            return self._send_bytes(204, None, None, extra={
                'Access-Control-Allow-Methods': 'GET, HEAD, POST, OPTIONS',
                'Access-Control-Allow-Headers': 'Range, Content-Type, Accept, Origin',
                'Access-Control-Max-Age': '600',
            })

        try:
            if pathname == '/health':
                relay = (os.environ.get('STREAM_RELAY_URL') or DEFAULT_STREAM_RELAY).strip().rstrip('/')
                payload = {'ok': True, 'service': 'somu-movie-box', 'release': '2027-01-01.6',
                           'streamRelay': relay}
                try:
                    import bot as _bot
                    payload['publicUrl'] = _bot.public_base()
                    st = _bot.get_status()
                    last_poll = st.get('last_poll_at')
                    payload['bot'] = {
                        'configured': bool(_bot.get_token()),
                        'running': bool(st.get('running')),
                        'username': st.get('username'),
                        'lastError': st.get('last_error'),
                        'lastPollAgo': round(time.time() - last_poll, 1) if last_poll else None,
                    }
                except Exception:
                    pass
                return self.send_json(payload)

            if pathname == '/tabs':
                return self.send_json(cache_get_or_set('tabs', 300, client.tabs))

            if pathname == '/home':
                tab_id = int_arg(q, 'tabId', 1, 0, 100000)
                page = int_arg(q, 'page', 1, 1, 100)
                if tab_id == 1 and str(env('SOMU_HOME_MODE', 'hindi')).lower() != 'classic':
                    try:
                        cached = cache_get('home:hindi:v5', 300)
                        if cached is None:
                            cached = build_hindi_home()
                            rows_n = sum(1 for it in cached['data']['items']
                                         if it.get('type') == 'SUBJECTS_MOVIE')
                            cache_set('home:hindi:v5', cached, 300 if rows_n >= 8 else 45)
                        return self.send_json(cached)
                    except Exception as e:
                        sys.stderr.write('[home] hindi layout failed, falling back: %s\n' % e)
                key = 'home:%s:%s' % (tab_id, page)
                return self.send_json(cache_get_or_set(key, 300, lambda: client.home_tab(tab_id, page)))

            if pathname == '/search':
                keyword = str(q.get('q') or '').strip()
                if not keyword:
                    return self.err_json('q is required', 400)
                if len(keyword) > 120:
                    return self.err_json('query too long', 400)
                page = int_arg(q, 'page', 1, 1, 500)
                per_page = int_arg(q, 'perPage', 20, 1, 40)
                key = 'search:%s:%s:%s' % (keyword.lower(), page, per_page)
                return self.send_json(cache_get_or_set(
                    key, 120, lambda: client.search(keyword, page, per_page)))

            if pathname == '/suggest':
                keyword = str(q.get('q') or '').strip()
                if not keyword:
                    return self.send_json({'code': 0, 'message': 'ok', 'data': {'items': []}})
                if len(keyword) > 80:
                    return self.err_json('query too long', 400)
                return self.send_json(cache_get_or_set(
                    'suggest:' + keyword.lower(), 120, lambda: client.search_suggest(keyword)))

            if pathname == '/detail':
                sid = required_subject_id(q)
                return self.send_json(cache_get_or_set('detail:' + sid, 600, lambda: client.detail(sid)))

            if pathname == '/season':
                sid = required_subject_id(q)
                return self.send_json(cache_get_or_set('season:' + sid, 600, lambda: client.season_info(sid)))

            if pathname == '/play':
                sid = required_subject_id(q)
                se = int_arg(q, 'se', 0, 0, 1000)
                ep = int_arg(q, 'ep', 0, 0, 10000)
                raw_dp = str(q.get('detailPath') or '').strip()
                dp = raw_dp if re.match(r'^[0-9A-Za-z]{1,32}$', raw_dp) else base62_detail_path(sid)
                payload = client.web_play(sid, se, ep, dp)
                if isinstance(payload, dict):
                    payload['detailPath'] = dp
                    payload['referer'] = DETAIL_SITE + '/detail/' + dp
                return self.send_json(payload)

            if pathname == '/captions':
                return self.serve_captions(q)

            if pathname == '/subtitle':
                return self.serve_subtitle(q)

            if pathname == '/stream':
                return self.serve_stream(q)

            if pathname == '/image':
                return self.serve_image(q)

            if pathname == '/telegram':
                return self.handle_telegram()

            return self.err_json('not found', 404)
        except BadArg as e:
            return self.err_json(str(e), 400)
        except MboxError as e:
            return self.err_json(str(e), 502)
        except (BrokenPipeError, ConnectionResetError):
            self.close_connection = True
        except Exception as e:
            sys.stderr.write('[api] unexpected error on %s: %s\n%s\n' % (
                pathname, e, traceback.format_exc()))
            try:
                return self.err_json('Unexpected server error', 500)
            except Exception:
                pass

    # ---- /api/captions
    def serve_captions(self, q):
        sid = required_subject_id(q)
        resource_id = str(q.get('resourceId') or '').strip()
        if not resource_id or len(resource_id) > 40 or not re.match(r'^[0-9A-Za-z_-]+$', resource_id):
            return self.err_json('resourceId is required', 400)
        episode = int_arg(q, 'episode', 0, 0, 10000)
        captions = []
        try:
            ext = client.ext_captions(sid, resource_id, episode)
            captions = ((ext.get('data') or {}).get('extCaptions')) or []
        except Exception:
            captions = []
        if not captions:
            try:
                caps = client.stream_captions(sid, resource_id)
                d = caps.get('data') or {}
                captions = d.get('extCaptions') or d.get('captions') or []
            except Exception:
                captions = []
        out = []
        for c in captions if isinstance(captions, list) else []:
            if not isinstance(c, dict):
                continue
            url = c.get('url')
            if not url:
                continue
            try:
                safe = safe_http_url(url, STREAM_HOST_SUFFIXES)
            except Exception:
                continue
            out.append({
                'id': c.get('id'),
                'lan': c.get('lan') or 'und',
                'lanName': c.get('lanName') or c.get('lan') or 'Subtitle',
                'url': '/api/subtitle?url=' + urllib.parse.quote(safe, safe=''),
            })
        return self.send_json({'code': 0, 'data': {'captions': out}})

    # ---- /api/subtitle
    def serve_subtitle(self, q):
        try:
            url = safe_http_url(q.get('url') or '', STREAM_HOST_SUFFIXES)
        except BadArg as e:
            return self.err_json(str(e), 400)

        def check(next_url):
            if not host_allowed(host_of(next_url), STREAM_HOST_SUFFIXES):
                raise BadArg('Subtitle host not allowed')

        try:
            r = follow(url, method='GET', headers={
                'User-Agent': UA,
                'Referer': DETAIL_SITE + '/',
                'Accept': '*/*',
            }, timeout=20, max_redirects=3, validate=check)
        except Exception:
            return self.err_json('Subtitle fetch failed', 502)
        try:
            if r.status != 200:
                return self.err_json('Subtitle fetch failed', 502)
            text = r.read_all().decode('utf-8', errors='replace')
        finally:
            r.close()
        if text.startswith('\ufeff'):
            text = text[1:]
        if '-->' not in text:
            return self.err_json('Unsupported subtitle format', 502)
        lines = [ln.replace(',', '.') for ln in re.split(r'\r\n|\n|\r', text)]
        vtt = 'WEBVTT\n\n' + '\n'.join(lines).strip() + '\n'
        return self._send_bytes(200, 'text/vtt; charset=utf-8', vtt.encode('utf-8'),
                                cache='public, max-age=300')

    # ---- /api/stream : proxy video/audio with Range support
    def serve_stream(self, q):
        try:
            url = safe_http_url(q.get('url') or '', STREAM_HOST_SUFFIXES)
        except BadArg as e:
            return self.err_json(str(e), 400)
        referer = safe_referer(q.get('ref') or '')
        headers = {
            'User-Agent': UA,
            'Referer': referer,
            'Accept': '*/*',
            'Accept-Encoding': 'identity',
        }
        rng = self.headers.get('Range')
        if rng:
            headers['Range'] = rng
        method = self.command.upper()

        def check(next_url):
            if not host_allowed(host_of(next_url), STREAM_HOST_SUFFIXES):
                raise BadArg('Stream host not allowed')

        try:
            r = follow(url, method='HEAD' if method == 'HEAD' else 'GET', headers=headers,
                       timeout=0, max_redirects=3, validate=check)
        except BadArg as e:
            return self.err_json(str(e), 403 if str(e) == 'Stream host not allowed' else 400)
        except Exception:
            return self.err_json('Stream request failed', 502)

        status = r.status
        if status not in (200, 206, 416):
            r.close()
            return self.err_json('Stream upstream HTTP %d' % status,
                                 403 if status == 403 else 404 if status == 404 else 429 if status == 429 else 502)

        try:
            self.send_response(status)
            for hn in ('content-type', 'content-range', 'accept-ranges', 'last-modified', 'etag', 'content-length'):
                if r.headers.get(hn):
                    self.send_header(hn.title() if hn != 'etag' else 'ETag', r.headers[hn])
            self.send_header('Cache-Control', 'no-store')
            self.send_header('X-Accel-Buffering', 'no')
            if str(q.get('dl') or '').strip().lower() in ('1', 'true', 'yes'):
                fname = download_filename(q.get('name') or '')
                ascii_name = fname.encode('ascii', 'ignore').decode('ascii') or 'video.mp4'
                self.send_header('Content-Disposition',
                                 'attachment; filename="%s"; filename*=UTF-8\'\'%s' % (
                                     ascii_name, urllib.parse.quote(fname, safe='')))
            self._harden()
            if not r.headers.get('content-length') and method != 'HEAD':
                self.send_header('Connection', 'close')
                self.close_connection = True
            self.end_headers()
            if method == 'HEAD':
                return
            while True:
                chunk = r.read(65536)
                if not chunk:
                    break
                self.wfile.write(chunk)
        except (BrokenPipeError, ConnectionResetError, socket.timeout, TimeoutError, OSError):
            self.close_connection = True
        finally:
            r.close()

    # ---- /api/image : proxy posters/backdrops
    def serve_image(self, q):
        try:
            url = safe_http_url(q.get('url') or '', IMAGE_HOST_SUFFIXES)
        except BadArg as e:
            return self.err_json(str(e), 400)
        headers = {
            'User-Agent': UA,
            'Referer': DETAIL_SITE + '/',
            'Accept': 'image/avif,image/webp,image/apng,image/*,*/*;q=0.8',
            'Accept-Encoding': 'identity',
        }

        def check(next_url):
            if not host_allowed(host_of(next_url), IMAGE_HOST_SUFFIXES):
                raise BadArg('Image redirect not allowed')

        attempts = 2
        last_err = None
        last_status = 0
        for attempt in range(attempts):
            if attempt > 0:
                sleep(200)
            try:
                r = follow(url, method='GET', headers=headers, timeout=30,
                           max_redirects=3, validate=check)
            except BadArg as e:
                return self.err_json(str(e), 400)
            except Exception as e:
                last_err = str(e)
                continue
            status = r.status
            ctype = str(r.headers.get('content-type') or '').split(';')[0].strip().lower()
            ok_type = ctype in ('', 'application/octet-stream', 'binary/octet-stream') or ctype.startswith('image/')
            if status != 200 or not ok_type:
                r.close()
                last_status = status
                if status in (429, 500, 502, 503, 504):
                    continue
                return self.err_json('Image upstream HTTP %d' % status, 502)
            try:
                self.send_response(200)
                self.send_header('Content-Type', ctype or 'image/jpeg')
                if r.headers.get('content-length'):
                    self.send_header('Content-Length', r.headers['content-length'])
                else:
                    self.send_header('Connection', 'close')
                    self.close_connection = True
                self.send_header('Cache-Control', 'public, max-age=604800, immutable')
                self._harden()
                self.end_headers()
                if self.command == 'HEAD':
                    return
                while True:
                    chunk = r.read(65536)
                    if not chunk:
                        break
                    self.wfile.write(chunk)
                return
            except (BrokenPipeError, ConnectionResetError, socket.timeout, TimeoutError, OSError):
                self.close_connection = True
                return
            finally:
                r.close()
        return self.err_json('Image request failed: ' + (last_err or ('HTTP %d' % last_status)), 502)

    # ---- /api/telegram : Telegram webhook (optional)
    def handle_telegram(self):
        if self.command.upper() != 'POST':
            return self.send_json({'ok': True, 'service': 'somu-telegram-webhook'})
        try:
            import bot as tgbot
        except Exception as e:
            return self.err_json('bot module unavailable: ' + str(e), 500)
        token = tgbot.get_token()
        if token:
            expected = tgbot.webhook_secret(token)
            got = str(self.headers.get('X-Telegram-Bot-Api-Secret-Token') or '')
            if got != expected:
                return self.err_json('forbidden', 403)
        raw = self.read_body()
        try:
            update = json.loads(raw.decode('utf-8')) if raw else None
        except Exception:
            update = None
        if isinstance(update, dict):
            try:
                tgbot.handle_update(update)
            except Exception as e:
                sys.stderr.write('[telegram] update error: %s\n' % e)
        return self.send_json({'ok': True})

    # ---- static SPA files
    def serve_static(self, pathname):
        rel = pathname if pathname != '/' else '/index.html'
        base = os.path.realpath(ROOT)
        file_path = os.path.realpath(os.path.join(base, '.' + rel))
        if not (file_path == base or file_path.startswith(base + os.sep)):
            return self.err_json('forbidden', 403)
        if not os.path.isfile(file_path):
            file_path = os.path.join(base, 'index.html')
        if not os.path.isfile(file_path):
            return self.err_json('not found', 404)
        ext = os.path.splitext(file_path)[1].lower()
        ctype = MIME.get(ext) or 'application/octet-stream'
        try:
            with open(file_path, 'rb') as fh:
                data = fh.read()
        except Exception:
            return self.err_json('not found', 404)
        is_static = rel.startswith('/static/') or rel == '/logo.png'
        extra = None
        if (len(data) >= 512 and ext in ('.html', '.css', '.js', '.json', '.svg', '.txt')
                and self._accepts_gzip()):
            data = gzip.compress(data, compresslevel=6)
            extra = {'Content-Encoding': 'gzip', 'Vary': 'Accept-Encoding'}
        cache = 'public, max-age=604800' if is_static else 'no-cache'
        return self._send_bytes(200, ctype, data, extra=extra, cache=cache)


def make_server(host, port):
    srv = ThreadingHTTPServer((host, port), Handler)
    srv.daemon_threads = True
    return srv


def main():
    host = os.environ.get('HOST') or ('0.0.0.0' if os.environ.get('PORT') else '127.0.0.1')
    port = int(os.environ.get('PORT') or 8090)
    srv = make_server(host, port)
    print('SOMU MOVIE BOX (python) on http://%s:%d' % (host, port), flush=True)
    try:
        srv.serve_forever()
    except KeyboardInterrupt:
        pass


if __name__ == '__main__':
    main()
