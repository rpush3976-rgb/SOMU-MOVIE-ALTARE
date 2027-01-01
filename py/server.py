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
    read_state,
    request_buffer,
    write_state,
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
    gl = genre.lower()
    if 'erotic' in gl or 'hentai' in gl or gl == 'adult' or 'adult' in [x.strip() for x in gl.split(',')]:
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
_HOME_BUILD_LOCK = threading.Lock()
_DUB_CACHE = None
_DUB_CACHE_LOCK = threading.Lock()
_DUB_TTL = 7 * 24 * 3600
_DETAIL_CALLS = [0]
_DETAIL_SEM = threading.Semaphore(8)
HOLLY_COUNTRIES = ('united states', 'united kingdom', 'canada', 'australia', 'new zealand', 'ireland')


def _home_disk_get(max_age):
    st = read_state('homehindi')
    if not isinstance(st, dict):
        return None
    if time.time() - float(st.get('at') or 0) > max_age:
        return None
    val = st.get('val')
    if isinstance(val, dict) and (val.get('data') or {}).get('items'):
        return val
    return None


def _home_disk_set(val):
    try:
        write_state('homehindi', {'at': time.time(), 'val': val})
    except Exception:
        pass


def _langs_of(it):
    return [x.strip().lower() for x in str((it or {}).get('language') or '').split(',') if x.strip()]


def _looks_hindi(it):
    title = str((it or {}).get('title') or '').lower()
    if '[hindi]' in title:
        return True
    corner = str((it or {}).get('corner') or '').lower()
    return 'hindi' in corner


def _is_south(it):
    return any(x in ('telugu', 'tamil', 'malayalam', 'kannada') for x in _langs_of(it))


def _is_movie(it):
    try:
        return int(it.get('subjectType')) == 1
    except Exception:
        return False


def _is_series(it):
    try:
        return int(it.get('subjectType')) == 2
    except Exception:
        return False


def _same_country(it, name):
    return str((it or {}).get('countryName') or '').strip().lower() == name.lower()


def _in_countries(it, names):
    return str((it or {}).get('countryName') or '').strip().lower() in names


def _is_anime(it):
    try:
        if int(it.get('subjectType')) == 0:
            return True
    except Exception:
        pass
    if _same_country(it, 'Japan'):
        return True
    return 'anime' in str((it or {}).get('genre') or '').lower()


def _strip_hindi_tag(title):
    t = str(title or '').strip()
    if '[hindi]' in t.lower():
        return t
    t = re.sub(r'\s*\[(?:English|Original(?: Audio)?|Japanese|Korean|Chinese|Mandarin|Spanish|French|German|Multi(?: Audio)?|Dual(?: Audio)?|Hindi dub|English dub)\]\s*$', '', t, flags=re.I).strip()
    return (t + ' [Hindi]') if t else t


def _card_from_detail(base, detail, title=None, sid=None):
    b = base or {}
    d = detail or {}
    raw = {
        'subjectId': sid or d.get('subjectId') or b.get('subjectId'),
        'title': title or d.get('title') or b.get('title') or '',
        'subjectType': b.get('subjectType') if b.get('subjectType') is not None else d.get('subjectType'),
        'releaseDate': b.get('releaseDate') or d.get('releaseDate') or '',
        'genre': b.get('genre') or d.get('genre') or '',
        'language': b.get('language') or d.get('language') or '',
        'countryName': b.get('countryName') or d.get('countryName') or '',
        'corner': 'Hindi',
        'imdbRatingValue': b.get('imdbRatingValue') if b.get('imdbRatingValue') is not None else d.get('imdbRatingValue'),
        'cover': b.get('cover') or d.get('cover'),
        'hasResource': b.get('hasResource', d.get('hasResource', True)),
    }
    return _slim_subject(raw)


def _dub_cache():
    global _DUB_CACHE
    if _DUB_CACHE is None:
        st = read_state('dubcache')
        now = time.time()
        cache = {}
        if isinstance(st, dict):
            for k, v in st.items():
                if isinstance(v, dict) and now - float(v.get('at') or 0) <= _DUB_TTL:
                    cache[str(k)] = v
        _DUB_CACHE = cache
    return _DUB_CACHE


def _dub_cache_put(sid, subject):
    cache = _dub_cache()
    with _DUB_CACHE_LOCK:
        cache[str(sid)] = {'at': int(time.time()), 'subject': subject}
        if len(cache) > 400:
            for k in sorted(cache, key=lambda x: float(cache[x].get('at') or 0))[:len(cache) - 400]:
                cache.pop(k, None)
        try:
            write_state('dubcache', cache)
        except Exception:
            pass


def _hindi_variant(it):
    """Return the Hindi-audio card for a catalogue item.

    Titles that are already Hindi come back immediately; others are resolved
    through /subject-api/get (cached for days) so we find the Hindi dub even
    when the host runs outside India and the list endpoint only shows the
    original-language subject.
    """
    if not isinstance(it, dict):
        return None
    sid = str(it.get('subjectId') or '')
    if not sid:
        return None
    if _looks_hindi(it) or 'hindi' in _langs_of(it):
        out = dict(it)
        out['corner'] = 'Hindi'
        return out
    cache = _dub_cache()
    hit = cache.get(sid)
    if isinstance(hit, dict) and time.time() - float(hit.get('at') or 0) <= _DUB_TTL:
        sub = hit.get('subject')
        return dict(sub) if isinstance(sub, dict) else None
    _DETAIL_CALLS[0] += 1
    try:
        with _DETAIL_SEM:
            d = (client.detail(sid) or {}).get('data') or {}
    except Exception:
        return None
    if not isinstance(d, dict) or not d.get('subjectId'):
        return None
    if _looks_hindi(d) or 'hindi' in _langs_of(d):
        sub = _card_from_detail(it, d, title=_strip_hindi_tag(d.get('title') or it.get('title')))
        _dub_cache_put(sid, sub)
        return sub
    hi = None
    for x in (d.get('dubs') or []):
        if not isinstance(x, dict) or not x.get('subjectId'):
            continue
        code = str(x.get('lanCode') or '').lower()
        name = str(x.get('lanName') or '').lower()
        if code == 'hi' or 'hindi' in name:
            hi = x
            break
    if hi and str(hi.get('subjectId')) != sid:
        sub = _card_from_detail(it, d, title=_strip_hindi_tag(it.get('title') or d.get('title')),
                                sid=str(hi.get('subjectId')))
        _dub_cache_put(sid, sub)
        return sub
    _dub_cache_put(sid, None)
    return None


def _browse(name, pages=(1,), **params):
    out = []
    counts = []
    last_err = ''
    for p in pages:
        try:
            r = client.browse(page=p, per_page=20, **params)
            xs = (r.get('data') or {}).get('items') or []
            counts.append(len(xs))
            for it in xs:
                s = _slim_subject(it)
                if s:
                    out.append(s)
        except Exception as e:
            last_err = str(e)[:140]
            counts.append('ERR')
            break
    _HOME_DIAG[name] = {'n': len(out), 'c': counts, 'err': last_err}
    return out


def _search(name, keyword, page=1, per_page=20):
    out = []
    last_err = ''
    try:
        r = client.search(keyword, page, per_page)
        xs = (r.get('data') or {}).get('items') or []
        for it in xs:
            s = _slim_subject(it)
            if s:
                out.append(s)
        _HOME_DIAG[name] = {'n': len(out), 'c': [len(xs)], 'err': last_err}
    except Exception as e:
        _HOME_DIAG[name] = {'n': 0, 'c': [], 'err': str(e)[:140]}
    return out


def _tab_rows(tab_id):
    try:
        d = client.home_tab(tab_id, 1) or {}
    except Exception as e:
        _HOME_DIAG['tab%s' % tab_id] = {'err': str(e)[:120]}
        return []
    rows = []
    for block in (d.get('data') or {}).get('items') or []:
        if block.get('type') != 'SUBJECTS_MOVIE':
            continue
        subs = []
        for it in block.get('subjects') or []:
            s = _slim_subject(it)
            if s:
                subs.append(s)
        if subs:
            rows.append({'title': str(block.get('title') or ''), 'subjects': subs})
    _HOME_DIAG['tab%s' % tab_id] = {'rows': len(rows), 'n': sum(len(r['subjects']) for r in rows)}
    return rows


def _hindi_variants(items, need=8, cap=10, pred=None, skip_sids=None, skip_out=None):
    if need <= 0:
        return []
    skip_ids = set(str(x) for x in (skip_sids or [])) | set(str(x) for x in (skip_out or []))
    cand = []
    seen = set()
    for it in items or []:
        if not isinstance(it, dict):
            continue
        sid = str(it.get('subjectId') or '')
        if not sid or sid in seen or sid in skip_ids:
            continue
        if pred is not None:
            try:
                if not pred(it):
                    continue
            except Exception:
                continue
        seen.add(sid)
        cand.append(it)
        if len(cand) >= cap:
            break
    out = []
    out_sids = set()
    for i in range(0, len(cand), 4):
        batch = cand[i:i + 4]
        try:
            with ThreadPoolExecutor(max_workers=len(batch)) as ex:
                subs = list(ex.map(_hindi_variant, batch))
        except Exception:
            subs = [None] * len(batch)
        for sub in subs:
            if not isinstance(sub, dict):
                continue
            sub_sid = str(sub.get('subjectId') or '')
            if not sub_sid or sub_sid in out_sids or sub_sid in skip_ids:
                continue
            out_sids.add(sub_sid)
            out.append(sub)
        if len(out) >= max(0, need):
            break
    return out[:max(0, need)]


def build_hindi_home():
    """Home layout: Indian rows + out-of-India rows, all in Hindi audio.

    Runs on hosts outside India too: MovieBox returns region-specific lists, so
    Hindi dub variants for originals are resolved through subject detail and
    cached on disk.
    """
    try:
        client.ensure_token(False)
    except Exception as e:
        sys.stderr.write('[home] token warm failed, retrying once: %s\n' % e)
        time.sleep(1.0)
        client.ensure_token(False)
    _HOME_DIAG.clear()
    _DETAIL_CALLS[0] = 0
    queries = {
        'trending_hindi': lambda: _browse('trending_hindi', (1,), subject_type=1, classify='Hindi dub', sort='Hottest'),
        'latest_hindi': lambda: _browse('latest_hindi', (1,), subject_type=1, classify='Hindi dub', sort='Latest'),
        'india_hindi': lambda: _browse('india_hindi', (1,), subject_type=1, country='India', classify='Hindi dub', sort='Hottest'),
        'hollywood_hindi': lambda: _browse('hollywood_hindi', (1,), subject_type=1, country='United States', classify='Hindi dub', sort='Hottest'),
        'series_hindi': lambda: _browse('series_hindi', (1,), subject_type=2, classify='Hindi dub', sort='Hottest'),
        'kdrama_hindi': lambda: _browse('kdrama_hindi', (1,), subject_type=2, country='Korea', classify='Hindi dub', sort='Hottest'),
        'raw_india_movies': lambda: _browse('raw_india_movies', (1,), subject_type=1, country='India', sort='Hottest'),
        'raw_india_series': lambda: _browse('raw_india_series', (1,), subject_type=2, country='India', sort='Hottest'),
        'india_series_search': lambda: _search('india_series_search', 'Indian series', 1, 20),
        'raw_us_series': lambda: _browse('raw_us_series', (1,), subject_type=2, country='United States', sort='Hottest'),
        'raw_korea_series': lambda: _browse('raw_korea_series', (1,), subject_type=2, country='Korea', sort='Hottest'),
        'raw_japan_anime': lambda: _browse('raw_japan_anime', (1,), subject_type=0, country='Japan', sort='Hottest'),
        'tamil_list': lambda: _browse('tamil_list', (1,), subject_type=1, classify='Tamil dub', sort='Hottest'),
        'telugu_list': lambda: _browse('telugu_list', (1,), subject_type=1, classify='Telugu dub', sort='Hottest'),
        'tab2': lambda: _tab_rows(2),
        'tab5': lambda: _tab_rows(5),
        'tab8': lambda: _tab_rows(8),
    }
    res = {}
    with ThreadPoolExecutor(max_workers=6) as ex:
        futs = {ex.submit(fn): name for name, fn in queries.items()}
        for fut in as_completed(futs):
            name = futs[fut]
            try:
                res[name] = fut.result()
            except Exception as e:
                _HOME_DIAG[name] = {'err': str(e)[:120]}
                res[name] = []

    def dedupe(items, limit=20):
        seen = set()
        out = []
        for it in items or []:
            if not isinstance(it, dict):
                continue
            sid = str(it.get('subjectId') or '')
            if not sid or sid in seen:
                continue
            seen.add(sid)
            out.append(it)
            if len(out) >= limit:
                break
        return out

    tabs = {2: res.get('tab2') or [], 5: res.get('tab5') or [], 8: res.get('tab8') or []}

    def arranged(tab_id, prefer_words):
        pref, rest = [], []
        for row in (tabs.get(tab_id) or []):
            title = str(row.get('title') or '').lower()
            if any(w in title for w in prefer_words):
                pref.append(row)
            else:
                rest.append(row)
        return pref + rest

    def subjects_of(rows, pred=None):
        out = []
        for row in rows:
            for s in row.get('subjects') or []:
                if pred is None or pred(s):
                    out.append(s)
        return out

    trending_d = res.get('trending_hindi') or []
    latest_d = res.get('latest_hindi') or []
    india_d = res.get('india_hindi') or []
    holly_d = res.get('hollywood_hindi') or []
    series_d = res.get('series_hindi') or []
    kdrama_d = res.get('kdrama_hindi') or []

    holly_cands = subjects_of(
        arranged(2, ('box office', 'worldwide', 'trending', 'marvel', 'dc', 'action', 'adventure', 'fantasy', 'imdb')),
        lambda s: _is_movie(s) and _in_countries(s, HOLLY_COUNTRIES))

    hseries_d = [x for x in series_d if _is_series(x) and _in_countries(x, HOLLY_COUNTRIES)]
    hseries_cands = dedupe((res.get('raw_us_series') or []) + subjects_of(
        arranged(5, ('all time', 'trending', 'new releases', 'hot returnings', 'epic fantasy', 'superhero', 'fiction', 'cop', 'medical', 'live-action')),
        lambda s: _is_series(s) and _in_countries(s, HOLLY_COUNTRIES)), 30)

    kd_cands = dedupe((res.get('raw_korea_series') or []) + subjects_of(
        arranged(5, ('k-drama',)), lambda s: _is_series(s) and _same_country(s, 'Korea')), 30)

    anime_d = [x for x in series_d if _is_anime(x)]
    anime_cands = dedupe((res.get('raw_japan_anime') or []) + subjects_of(
        arranged(8, ('must-watch', 'trending', 'anime', 'super power', 'isekai', 'dark fantasy', 'gore', 'temporal')),
        _is_anime), 30)

    idrama_d = [x for x in series_d if _is_series(x) and _same_country(x, 'India')]
    idrama_cands = dedupe(
        (res.get('raw_india_series') or [])
        + [x for x in (res.get('india_series_search') or []) if _is_series(x) and _same_country(x, 'India')]
        + [x for x in series_d if _same_country(x, 'India')], 30)

    raw_in = res.get('raw_india_movies') or []
    south_d = [x for x in india_d if _is_south(x)]
    south_cands = dedupe(
        [x for x in raw_in if _is_south(x)]
        + [x for x in (res.get('tamil_list') or []) + (res.get('telugu_list') or [])
           if _is_movie(x) and (_same_country(x, 'India') or _is_south(x))], 30)

    bolly_d = [x for x in india_d if not _is_south(x)]
    bolly_cands = dedupe([x for x in raw_in if not _is_south(x)], 30)

    def need_for(base, target):
        n = len(dedupe(base, 20))
        return (max(0, target - n) + 2) if n < target else 0

    enrich_plan = {
        'holly': (holly_d, holly_cands, 10, 14, lambda s: _is_movie(s)),
        'hseries': (hseries_d, hseries_cands, 10, 20, lambda s: _is_series(s)),
        'kdrama': (kdrama_d, kd_cands, 10, 12, lambda s: _is_series(s)),
        'anime': (anime_d, anime_cands, 10, 12, _is_anime),
        'idrama': (idrama_d, idrama_cands, 10, 12,
                   lambda s: _is_series(s) and _same_country(s, 'India')),
        'south': (south_d, south_cands, 10, 12, lambda s: _is_movie(s)),
        'bolly': (bolly_d, bolly_cands, 10, 12, lambda s: _is_movie(s)),
    }
    enriched = {}
    with ThreadPoolExecutor(max_workers=7) as ex:
        futs = {}
        for key, (base, cands, target, cap, pred) in enrich_plan.items():
            need = need_for(base, target)
            if cands and need > 0:
                futs[ex.submit(_hindi_variants, cands, need, cap, pred, None,
                               [x.get('subjectId') for x in dedupe(base, 20)])] = key
        for fut in as_completed(futs):
            key = futs[fut]
            try:
                enriched[key] = fut.result()
            except Exception:
                enriched[key] = []

    def merged(base, key, fallback):
        out = dedupe(dedupe(base, 20) + (enriched.get(key) or []), 20)
        if not out:
            out = dedupe(fallback, 10)
        return out

    holly = merged(holly_d, 'holly', holly_cands)
    hseries = merged(hseries_d, 'hseries', hseries_cands)
    kdrama = merged(kdrama_d, 'kdrama', kd_cands)
    anime = merged(anime_d, 'anime', anime_cands)
    idrama = merged(idrama_d, 'idrama', idrama_cands)
    south = merged(south_d, 'south', south_cands or south_d)
    bolly = merged(bolly_d, 'bolly', bolly_cands)

    all_cards = dedupe(trending_d + latest_d + holly_d + india_d + series_d + kdrama_d
                       + holly + hseries + kdrama + anime + idrama + south + bolly, 60)
    trending = dedupe(trending_d + holly + kdrama + bolly[:4] + anime[:4] + idrama[:3], 20)
    latest = dedupe(latest_d + sorted(all_cards, key=lambda x: str(x.get('releaseDate') or ''), reverse=True), 20)

    rows = []
    row_counts = {}

    def add(title, items):
        items = dedupe(items, 20)
        row_counts[title] = len(items)
        if items:
            rows.append({'type': 'SUBJECTS_MOVIE', 'title': title, 'subjects': items})

    add('Trending in Hindi', trending)
    add('Indian Drama', idrama)
    add('South Indian', south)
    add('Bollywood', bolly)
    add('Hollywood in Hindi', holly)
    add('Hollywood Series in Hindi', hseries)
    add('Top Anime', anime)
    add('K-Drama in Hindi', kdrama)
    add('Latest Hindi Dubbed', latest)

    _HOME_DIAG['detail_calls'] = _DETAIL_CALLS[0]
    _HOME_DIAG['rows'] = row_counts

    if not rows:
        raise MboxError('Hindi home returned no rows')

    items = []
    banners = []
    for it in trending[:5]:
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
        'tabId': 1, 'items': items, 'version': 'hindi-home-3',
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
                payload = {'ok': True, 'service': 'somu-movie-box', 'release': '2027-01-01.7',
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
                        cached = cache_get('home:hindi:v6', 900)
                        if cached is None:
                            with _HOME_BUILD_LOCK:
                                cached = cache_get('home:hindi:v6', 900)
                                if cached is None:
                                    cached = _home_disk_get(1800)
                                    if cached is not None:
                                        cache_set('home:hindi:v6', cached, 900)
                                    else:
                                        cached = build_hindi_home()
                                        row_items = [it for it in cached['data']['items']
                                                     if it.get('type') == 'SUBJECTS_MOVIE']
                                        rows_n = len(row_items)
                                        total_n = sum(len(it.get('subjects') or []) for it in row_items)
                                        if rows_n >= 9 and total_n >= 70:
                                            ttl = 900
                                            _home_disk_set(cached)
                                        elif rows_n >= 7:
                                            ttl = 300
                                        else:
                                            ttl = 45
                                        cache_set('home:hindi:v6', cached, ttl)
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
