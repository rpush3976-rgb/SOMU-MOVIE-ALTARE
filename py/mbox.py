# -*- coding: utf-8 -*-
"""MovieBox / aoneroom API client — pure Python stdlib port of lib/mbox.js.

Protocol recovered from MovieBox.apk (com.community.oneroom).
No third-party dependencies (urllib/http.client/ssl/hashlib only).
"""
import base64
import hashlib
import hmac
import http.client
import json
import os
import ssl
import tempfile
import threading
import time
import urllib.parse
import uuid

SECRET_B64 = '76iRl07s0xSN9jqmEWAt79EBJZulIQIsV64FZr2O'
API_HOSTS = [
    'api6.aoneroom.com',
    'api4sg.aoneroom.com',
    'api5.aoneroom.com',
    'api4.aoneroom.com',
    'api3.aoneroom.com',
]
WEB_HOSTS = ['h5-api.aoneroom.com', 'moviebox01.com', '123moviesfree.club', 'movieboxonline.net']
DETAIL_SITE = 'https://moviebox01.com'
UA = ('Mozilla/5.0 (Linux; Android 10; K) AppleWebKit/537.36 (KHTML, like Gecko) '
      'Chrome/159.0.0.0 Mobile Safari/537.36')
BASE62 = '0123456789abcdefghijklmnopqrstuvwxyzABCDEFGHIJKLMNOPQRSTUVWXYZ'


class MboxError(Exception):
    pass


# ---------------------------------------------------------------- state files
def _state_dir():
    d = os.environ.get('MOVIEBOX_STATE_DIR') or tempfile.gettempdir()
    try:
        os.makedirs(d, exist_ok=True)
    except OSError:
        pass
    return d


def _state_file(name):
    return os.path.join(_state_dir(), 'somu_' + name + '.json')


def read_state(name):
    try:
        with open(_state_file(name), 'r', encoding='utf-8') as fh:
            j = json.load(fh)
        return j if isinstance(j, dict) else None
    except Exception:
        return None


def write_state(name, val):
    try:
        tmp = _state_file(name) + '.%s.tmp' % uuid_hex()[:8]
        with open(tmp, 'w', encoding='utf-8') as fh:
            json.dump(val, fh)
        os.replace(tmp, _state_file(name))
    except Exception:
        pass


def clear_state(name):
    try:
        os.unlink(_state_file(name))
    except Exception:
        pass


# ---------------------------------------------------------------- helpers
def md5hex(data):
    if isinstance(data, str):
        data = data.encode('utf-8')
    return hashlib.md5(data).hexdigest()


def secret_bytes():
    s = SECRET_B64.replace('-', '+').replace('_', '/')
    s += '=' * (-len(s) % 4)
    return base64.b64decode(s)


def uuid_hex():
    return uuid.uuid4().hex


def uuid_v4():
    return str(uuid.uuid4())


def canonical_path(file):
    """Canonical path: percent-decode query, drop empties, sort by key."""
    pos = file.find('?')
    if pos == -1:
        return file
    p = file[:pos]
    query = file[pos + 1:]
    try:
        decoded = urllib.parse.unquote(query.replace('+', ' '), errors='strict')
    except Exception:
        decoded = query
    parts = [x for x in decoded.split('&') if x != '']
    parts.sort(key=lambda a: a.split('=')[0])
    return p + '?' + '&'.join(parts)


def base62_detail_path(subject_id, detail=None):
    if isinstance(detail, dict):
        du = detail.get('detailUrl') or ''
        if du:
            p = du
            try:
                p = urllib.parse.urlsplit(du).path
            except Exception:
                pass
            pos = p.find('/detail/')
            if pos != -1:
                seg = p[pos + 8:].strip('/')
                if seg:
                    return seg.split('/')[0]
    try:
        n = int(str(subject_id))
    except Exception:
        return str(subject_id)
    if n <= 0:
        return str(subject_id)
    out = []
    while n > 0:
        out.append(BASE62[n % 62])
        n //= 62
    return ''.join(out)


# ---------------------------------------------------------------- transport
def proxy_url():
    """Proxy resolution: MOVIEBOX_PROXY env first, then ./proxy.txt (first line)."""
    p = os.environ.get('MOVIEBOX_PROXY', '').strip()
    if p:
        return p
    try:
        with open(os.path.join(os.getcwd(), 'proxy.txt'), 'r', encoding='utf-8') as fh:
            for line in fh:
                line = line.strip()
                if line and not line.startswith('#'):
                    return line
    except Exception:
        pass
    return ''


def _parse_proxy(p):
    if '://' not in p:
        p = 'http://' + p
    u = urllib.parse.urlsplit(p)
    host = u.hostname or ''
    port = u.port or 80
    auth = None
    if u.username:
        user = urllib.parse.unquote(u.username)
        pw = urllib.parse.unquote(u.password or '')
        auth = 'Basic ' + base64.b64encode((user + ':' + pw).encode('utf-8')).decode('ascii')
    return host, port, auth


class StreamResponse(object):
    """Thin wrapper over http.client.HTTPResponse (keeps connection alive)."""

    def __init__(self, conn, resp, url):
        self._conn = conn
        self._resp = resp
        self.url = url
        self.status = resp.status
        self.headers = {}
        for k, v in resp.getheaders():
            kl = k.lower()
            if kl in self.headers and kl == 'set-cookie':
                self.headers[kl] += ', ' + v
            else:
                self.headers[kl] = v

    def read(self, n=65536):
        return self._resp.read(n)

    def read_all(self):
        chunks = []
        while True:
            c = self._resp.read(65536)
            if not c:
                break
            chunks.append(c)
        return b''.join(chunks)

    def resume(self):
        try:
            self._resp.read()
        except Exception:
            pass

    def close(self):
        try:
            self._resp.close()
        except Exception:
            pass
        try:
            self._conn.close()
        except Exception:
            pass

    def __enter__(self):
        return self

    def __exit__(self, *a):
        self.close()


def _request_once(url, method='GET', headers=None, body=None, timeout=30, proxy=None):
    u = urllib.parse.urlsplit(url)
    scheme = (u.scheme or 'https').lower()
    host = u.hostname or ''
    port = u.port or (443 if scheme == 'https' else 80)
    path = (u.path or '/') + (('?' + u.query) if u.query else '')
    if scheme not in ('http', 'https'):
        raise MboxError('bad scheme')

    h = {'Connection': 'close'}
    h.update(headers or {})
    h['Host'] = u.netloc
    body_bytes = None
    if body is not None:
        body_bytes = body.encode('utf-8') if isinstance(body, str) else body
        if not any(k.lower() == 'content-length' for k in h):
            h['Content-Length'] = str(len(body_bytes))

    tmo = float(timeout) if timeout else None
    ctx = ssl.create_default_context()
    if proxy and scheme == 'https':
        phost, pport, pauth = _parse_proxy(proxy)
        conn = http.client.HTTPSConnection(phost, pport, timeout=tmo or 30, context=ctx)
        tunnel_headers = {'Proxy-Authorization': pauth} if pauth else None
        conn.set_tunnel(host, port, headers=tunnel_headers)
    elif scheme == 'https':
        conn = http.client.HTTPSConnection(host, port, timeout=tmo or 30, context=ctx)
    else:
        if proxy:
            phost, pport, pauth = _parse_proxy(proxy)
            conn = http.client.HTTPConnection(phost, pport, timeout=tmo or 30)
            if pauth:
                h['Proxy-Authorization'] = pauth
            path = url  # absolute-form for plain HTTP proxies
        else:
            conn = http.client.HTTPConnection(host, port, timeout=tmo or 30)

    try:
        if tmo is None:
            # Long-lived media stream: bounded connect, unbounded read.
            conn.connect()
            if conn.sock is not None:
                conn.sock.settimeout(None)
        conn.putrequest(method.upper(), path, skip_host=True, skip_accept_encoding=True)
        for k, v in h.items():
            conn.putheader(str(k), str(v))
        conn.endheaders(body_bytes)
        resp = conn.getresponse()
        return StreamResponse(conn, resp, url)
    except Exception:
        try:
            conn.close()
        except Exception:
            pass
        raise


def follow(url, method='GET', headers=None, body=None, timeout=30, max_redirects=0, validate=None, proxy=None):
    """GET/HEAD etc. following up to max_redirects, validating each hop."""
    if proxy is None:
        proxy = proxy_url()
    current = url
    cur_method = method
    cur_body = body
    for hop in range(max_redirects + 1):
        r = _request_once(current, cur_method, headers, cur_body, timeout, proxy)
        status = r.status
        loc = r.headers.get('location')
        if status in (301, 302, 303, 307, 308) and loc and hop < max_redirects:
            r.close()
            nxt = urllib.parse.urljoin(current, loc)
            if validate is not None:
                validate(nxt)
            current = nxt
            if status == 303:
                cur_method = 'GET'
                cur_body = None
            continue
        return r
    raise MboxError('too many redirects')


def request_buffer(url, method='GET', headers=None, body=None, timeout=30, max_redirects=0, validate=None, proxy=None):
    if proxy is None:
        proxy = proxy_url()
    r = follow(url, method=method, headers=headers, body=body, timeout=timeout,
               max_redirects=max_redirects, validate=validate, proxy=proxy)
    try:
        data = r.read_all()
        status = r.status
        hdrs = r.headers
        final_url = r.url
    finally:
        r.close()

    class Buffered(object):
        pass

    out = Buffered()
    out.status = status
    out.headers = hdrs
    out.body = data
    out.url = final_url
    return out


# ---------------------------------------------------------------- client
_token_lock = threading.RLock()


class MovieBoxClient(object):
    def __init__(self, region=None, timezone=None):
        self.region = region or 'IN'
        self.timezone = timezone or 'Asia/Calcutta'
        st = read_state('client')
        self.device_id = (st or {}).get('device_id') or uuid_hex()
        self.gaid = (st or {}).get('gaid') or uuid_v4()
        if not st or not st.get('device_id'):
            write_state('client', {'device_id': self.device_id, 'gaid': self.gaid})

    def client_info(self):
        return json.dumps({
            'package_name': 'com.community.oneroom',
            'version_name': '4.0.03.1020.03',
            'version_code': 50020133,
            'os': 'android',
            'os_version': '14',
            'install_store': 'official',
            'brand': 'Google',
            'model': 'Pixel 8',
            'system_language': 'en',
            'net': 'NETWORK_WIFI',
            'region': self.region,
            'timezone': self.timezone,
            'sp_code': '',
            'device_id': self.device_id,
            'gaid': self.gaid,
        }, separators=(',', ':'))

    def headers_for(self, method, url, body, token):
        ts = str(int(round(time.time() * 1000)))
        u = urllib.parse.urlsplit(url)
        file = (u.path or '/') + (('?' + u.query) if u.query else '')
        body_str = str(body) if body is not None and body != '' else None
        body_md5 = md5hex(body_str) if body_str is not None else ''
        body_len = str(len(body_str.encode('utf-8'))) if body_str is not None else ''
        sig_str = '\n'.join([
            method.upper(),
            'application/json',
            'application/json',
            body_len,
            ts,
            body_md5,
            canonical_path(file),
        ])
        sig = base64.b64encode(hmac.new(secret_bytes(), sig_str.encode('utf-8'), hashlib.md5).digest()).decode('ascii')
        reversed_ts = ts[::-1]
        h = {
            'User-Agent': UA,
            'Accept': 'application/json',
            'Content-Type': 'application/json',
            'Connection': 'close',
            'x-client-token': ts + ',' + md5hex(reversed_ts),
            'x-tr-signature': ts + '|2|' + sig,
            'x-client-info': self.client_info(),
            'x-client-status': '0',
        }
        if token:
            h['Authorization'] = 'Bearer ' + token
        return h

    def curl_json(self, method, url, headers, body, timeout):
        timeout = max(1, int(timeout or 20))
        try:
            r = request_buffer(
                url,
                method=method,
                headers=headers,
                body=body if (body is not None and method != 'GET') else None,
                timeout=timeout,
                max_redirects=0,
            )
        except Exception as e:
            raise MboxError('Request failed: ' + str(e))
        return r.status, r.body.decode('utf-8', errors='replace')

    # ---- token handling
    def get_token(self):
        t = read_state('token')
        if t and t.get('token') and t.get('at') and (time.time() * 1000 - float(t.get('at') or 0) < 1800 * 1000):
            return t
        return None

    def save_token(self, token, host_idx):
        write_state('token', {'token': token, 'at': int(round(time.time() * 1000)), 'host_idx': host_idx})

    def clear_token(self):
        clear_state('token')

    def login(self, host_idx):
        base = 'https://' + API_HOSTS[host_idx % len(API_HOSTS)]
        url = base + '/wefeed-mobile-bff/user-api/visitor-login'
        body = '{}'
        status, resp = self.curl_json('POST', url, self.headers_for('POST', url, body, None), body, 15)
        if status != 200:
            raise MboxError('visitor-login HTTP %d on %s' % (status, base))
        j = None
        try:
            j = json.loads(resp)
        except Exception:
            pass
        token = ((j or {}).get('data') or {}).get('token') if isinstance(j, dict) else None
        if not token:
            raise MboxError('visitor-login bad response')
        self.save_token(token, host_idx)
        return token

    def ensure_token(self, force=False):
        if not force:
            t = self.get_token()
            if t:
                return t.get('token'), int(t.get('host_idx') or 0)
        # Serialise logins so parallel requests never race each other into a
        # burst of visitor-login calls (which the API throttles with HTTP 440).
        with _token_lock:
            if not force:
                t = self.get_token()
                if t:
                    return t.get('token'), int(t.get('host_idx') or 0)
            start = 0
            t = self.get_token()
            if t:
                start = int(t.get('host_idx') or 0)
            last = None
            for i in range(len(API_HOSTS)):
                idx = (start + i) % len(API_HOSTS)
                try:
                    token = self.login(idx)
                    return token, idx
                except Exception as e:
                    last = e
            raise MboxError('Token login failed: ' + (str(last) if last else 'unknown'))

    def request_json(self, method, path_, body=None, auth=True, timeout=20, retries=5):
        if isinstance(body, (dict, list)):
            body = json.dumps(body, separators=(',', ':'), ensure_ascii=False)
        last = None
        host_idx = 0
        token = None
        if auth:
            try:
                token, host_idx = self.ensure_token(False)
            except Exception as e:
                last = e
                token = None
        for attempt in range(retries):
            idx = (host_idx + attempt) % len(API_HOSTS)
            base = 'https://' + API_HOSTS[idx]
            if auth and not token:
                try:
                    token, tidx = self.ensure_token(True)
                    base = 'https://' + API_HOSTS[tidx]
                except Exception as e:
                    last = e
                    token = None
                    continue
            url = base + (path_ if path_.startswith('/') else '/' + path_)
            try:
                status, resp = self.curl_json(method, url, self.headers_for(method, url, body, token), body, timeout)
            except Exception as e:
                last = e
                token = None
                self.clear_token()
                continue
            if status in (401, 407, 440, 441) or status >= 500:
                last = MboxError('HTTP %d on %s%s' % (status, base, path_))
                token = None
                self.clear_token()
                continue
            if status >= 400:
                raise MboxError('HTTP %d %s%s: %s' % (status, base, path_, resp[:200]))
            try:
                j = json.loads(resp)
            except Exception:
                j = None
            if not isinstance(j, dict):
                raise MboxError('Non-JSON response from %s%s' % (base, path_))
            if 'code' in j and j.get('code') != 0:
                raise MboxError('API error %s %s for %s' % (j.get('code'), j.get('message') or '', path_))
            if auth and token:
                self.save_token(token, idx)
            return j
        raise MboxError('All API hosts failed for %s: %s' % (path_, str(last) if last else 'unknown'))

    def get(self, p):
        return self.request_json('GET', p, None, True)

    def post(self, p, body):
        return self.request_json('POST', p, body, True)

    # ---- endpoints
    def tabs(self):
        return self.get('/wefeed-mobile-bff/subject-api/bottom-tab')

    def home_tab(self, tab_id, page):
        return self.get('/wefeed-mobile-bff/tab-operating?tabId=%s&pageNum=%s' % (tab_id, page))

    def browse(self, subject_type=1, page=1, per_page=20, country='', classify='', genre='', sort='Hottest', year=''):
        """Filtered catalogue listing (e.g. Bollywood / Hindi dub / Hollywood-in-Hindi)."""
        body = {'page': int(page), 'perPage': int(per_page), 'subjectType': int(subject_type),
                'sort': sort or 'Hottest'}
        for k, v in (('country', country), ('classify', classify), ('genre', genre), ('year', year)):
            if v and str(v) != 'All':
                body[k] = str(v)
        return self.post('/wefeed-mobile-bff/subject-api/list', body)

    def search(self, keyword, page, per_page):
        return self.post('/wefeed-mobile-bff/subject-api/search',
                         {'keyword': keyword, 'page': page, 'perPage': per_page})

    def search_suggest(self, keyword):
        return self.get('/wefeed-mobile-bff/subject-api/search-suggest?keyword=' + urllib.parse.quote(str(keyword), safe=''))

    def detail(self, subject_id):
        return self.get('/wefeed-mobile-bff/subject-api/get?subjectId=' + urllib.parse.quote(str(subject_id), safe=''))

    def season_info(self, subject_id):
        return self.get('/wefeed-mobile-bff/subject-api/season-info?subjectId=' + urllib.parse.quote(str(subject_id), safe=''))

    def stream_captions(self, subject_id, stream_id):
        return self.get('/wefeed-mobile-bff/subject-api/get-stream-captions?subjectId=%s&streamId=%s' % (
            urllib.parse.quote(str(subject_id), safe=''), urllib.parse.quote(str(stream_id), safe='')))

    def ext_captions(self, subject_id, resource_id, episode):
        return self.get('/wefeed-mobile-bff/subject-api/get-ext-captions?subjectId=%s&resourceId=%s&episode=%d' % (
            urllib.parse.quote(str(subject_id), safe=''), urllib.parse.quote(str(resource_id), safe=''), int(episode or 0)))

    def web_play(self, subject_id, se, ep, detail_path):
        token, _host_idx = self.ensure_token(False)
        if not detail_path:
            detail_path = base62_detail_path(subject_id)
        # seep=all + x-fetch-thief1 are REQUIRED: without them the H5 play endpoint
        # only returns the 23s "old version discontinued" notice clip.
        q = urllib.parse.urlencode([
            ('seep', 'all'),
            ('subjectId', str(subject_id)),
            ('se', str(int(se or 0))),
            ('ep', str(int(ep or 0))),
            ('detailPath', detail_path),
            ('streamSignType', '1'),
            ('supportCodecs[hevc]', '1'),
            ('supportCodecs[h264]', '1'),
        ])
        page_url = DETAIL_SITE + '/movies/' + detail_path + '?id=' + urllib.parse.quote(str(subject_id), safe='')
        last = None
        for host in WEB_HOSTS:
            url = 'https://' + host + '/wefeed-h5api-bff/subject/play?' + q
            h = {
                'User-Agent': UA,
                'Accept': 'application/json',
                'Referer': page_url,
                'Accept-Language': 'en',
                'sec-ch-ua': '"Chromium";v="159", "Not/A)Brand";v="8"',
                'sec-ch-ua-mobile': '?1',
                'sec-ch-ua-platform': '"Android"',
                'sec-fetch-dest': 'empty',
                'sec-fetch-mode': 'cors',
                'sec-fetch-site': 'same-origin',
                'x-client-info': json.dumps({'timezone': self.timezone}, separators=(',', ':')),
                'x-no-high-risk-restrict': '0',
                'x-request-lang': 'en',
                'x-source': '',
                'x-u-aid': uuid_v4(),
                'x-vip-restrict': '0',
                'Authorization': 'Bearer ' + token,
                # These values end with a NON-BREAKING SPACE (U+00A0), exactly like
                # the MovieBox H5 web player sends them. A normal space, or a missing
                # x-fetch-thief1, returns only the 23s upgrade-notice preview clip.
                'x-fetc-url': 'h5sec\u00a0',
                'x-fetch-thief': 'everyday\u00a0',
                'x-fetch-thief1': 'everyday1\u00a0',
            }
            try:
                status, resp = self.curl_json('GET', url, h, None, 15)
            except Exception as e:
                last = e
                continue
            if status in (401, 441):
                try:
                    tr = self.ensure_token(True)
                    token = tr[0]
                    h['Authorization'] = 'Bearer ' + token
                    status, resp = self.curl_json('GET', url, h, None, 15)
                except Exception as e:
                    last = e
                    continue
            if status != 200:
                last = MboxError('web play HTTP %d on %s' % (status, host))
                continue
            try:
                j = json.loads(resp)
            except Exception:
                j = None
            if isinstance(j, dict) and j.get('code') == 0 and isinstance(j.get('data'), dict):
                return j
            last = MboxError('web play error %s %s on %s' % (
                (j or {}).get('code') if isinstance(j, dict) else '?',
                (j or {}).get('message') or '' if isinstance(j, dict) else '',
                host))
        raise MboxError(str(last) if last else 'web play failed')
