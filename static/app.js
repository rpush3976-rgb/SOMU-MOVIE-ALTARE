(() => {
  'use strict';

  const view = document.getElementById('view');
  const searchInput = document.getElementById('search-input');
  const searchClear = document.getElementById('search-clear');
  const suggestionsEl = document.getElementById('suggestions');

  const TABS = { 1: 'Home', 2: 'Movies', 5: 'TV Shows', 8: 'Anime', 23: 'Kids' };
  const POPULAR_SEARCHES = ['Avatar', 'Breaking Bad', 'Stranger Things', 'Interstellar', 'The Last of Us', 'One Piece', 'Dune', 'Anime'];
  const REDUCED_MOTION = !!(window.matchMedia && window.matchMedia('(prefers-reduced-motion: reduce)').matches);

  // Video CDN links only work with a MovieBox Referer, so the browser cannot
  // load them directly. Route video bytes through the free Vercel relay
  // (100 GB/month) instead of the Render workspace (5 GB/month). Search,
  // posters and metadata stay tiny and posters load directly from the image CDN.
  const STREAM_RELAY = (() => {
    try {
      const meta = document.querySelector('meta[name="stream-relay"]');
      const raw = meta ? String(meta.getAttribute('content') || '').trim() : '';
      return /^https?:\/\//i.test(raw) ? raw.replace(/\/+$/, '') : '';
    } catch (_) { return ''; }
  })();
  const RELAY_ORIGIN = (() => {
    try { return STREAM_RELAY ? new URL(STREAM_RELAY).origin : ''; } catch (_) { return ''; }
  })();
  function streamProxyUrl(rawUrl, referer) {
    let base = '';
    if (STREAM_RELAY) {
      try { base = new URL(window.location.origin).origin === RELAY_ORIGIN ? '' : STREAM_RELAY; } catch (_) { base = STREAM_RELAY; }
    }
    return base + '/api/stream?url=' + encodeURIComponent(rawUrl || '')
      + '&ref=' + encodeURIComponent(referer || 'https://moviebox01.com/');
  }
  const ICON_PLAY = '<svg class="btn-icon" viewBox="0 0 24 24" aria-hidden="true"><path d="M8 5.2v13.6c0 .8.9 1.3 1.6.9l10.2-6.8c.6-.4.6-1.3 0-1.7L9.6 4.3C8.9 3.9 8 4.4 8 5.2Z" fill="currentColor"/></svg>';
  const P_ICON = (() => {
    const svg = (inner) => `<svg viewBox="0 0 24 24" aria-hidden="true">${inner}</svg>`;
    return {
      play: svg('<path d="M8 5.2v13.6c0 .8.9 1.3 1.6.9l10.2-6.8c.6-.4.6-1.3 0-1.7L9.6 4.3C8.9 3.9 8 4.4 8 5.2Z" fill="currentColor"/>'),
      pause: svg('<rect x="6" y="5" width="4.3" height="14" rx="1.5" fill="currentColor"/><rect x="13.7" y="5" width="4.3" height="14" rx="1.5" fill="currentColor"/>'),
      back10: svg('<path d="M4.2 10.2A8 8 0 1 1 6.4 17" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round"/><path d="M4 4.8v5.4h5.4" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round"/><text x="12.2" y="15.9" text-anchor="middle" font-size="7.4" font-weight="800" fill="currentColor" font-family="Arial, Helvetica, sans-serif">10</text>'),
      fwd10: svg('<path d="M19.8 10.2A8 8 0 1 0 17.6 17" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round"/><path d="M20 4.8v5.4h-5.4" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round"/><text x="11.8" y="15.9" text-anchor="middle" font-size="7.4" font-weight="800" fill="currentColor" font-family="Arial, Helvetica, sans-serif">10</text>'),
      volume: svg('<path d="M4 9.6h3.4L12 5.6v12.8l-4.6-4H4Z" fill="currentColor"/><path d="M15.4 9.2a4 4 0 0 1 0 5.6M17.9 6.8a7.4 7.4 0 0 1 0 10.4" fill="none" stroke="currentColor" stroke-width="1.9" stroke-linecap="round"/>'),
      mute: svg('<path d="M4 9.6h3.4L12 5.6v12.8l-4.6-4H4Z" fill="currentColor"/><path d="m15.6 9.4 4.8 5.2m0-5.2-4.8 5.2" fill="none" stroke="currentColor" stroke-width="1.9" stroke-linecap="round"/>'),
      pip: svg('<rect x="3" y="5" width="18" height="14" rx="2.6" fill="none" stroke="currentColor" stroke-width="1.9"/><rect x="11.6" y="11.4" width="7.2" height="5.2" rx="1.3" fill="currentColor"/>'),
      full: svg('<path d="M9 4.5H4.5V9M15 4.5h4.5V9M9 19.5H4.5V15M15 19.5h4.5V15" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round"/>'),
      exitFull: svg('<path d="M4.5 9H9V4.5M19.5 9H15V4.5M4.5 15H9v4.5M19.5 15H15v4.5" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round"/>'),
      fit: svg('<path d="M4 8V4h4M20 8V4h-4M4 16v4h4M20 16v4h-4" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round"/><rect x="8.6" y="8.6" width="6.8" height="6.8" rx="1.4" fill="currentColor"/>'),
    };
  })();

  const state = {
    currentRoute: null,
    lastTabId: 1,
    homeCache: new Map(),
    rankings: new Map(),
    hero: null,
    search: { token: 0, q: '', page: 0, nextPage: null, hasMore: false, loading: false },
    watchSeq: 0,
    watch: null,
    detail: null,
    suggestSeq: 0,
    suggestTimer: null,
    playerCleanup: null,
    searchCache: new Map(),
    suggestCache: new Map(),
  };

  // ------------------------------------------------------------------ helpers
  function esc(value) {
    return String(value == null ? '' : value).replace(/[&<>"']/g, (ch) => ({
      '&': '&amp;',
      '<': '&lt;',
      '>': '&gt;',
      '"': '&quot;',
      "'": '&#39;',
    }[ch]));
  }

  function imgUrl(media) {
    if (!media) return '';
    const url = typeof media === 'string' ? media : (media.url || '');
    if (!url || !/^https?:\/\//i.test(url)) return '';
    // Load posters/backdrops directly from the image CDN so search/thumbnail
    // traffic never touches the app server. If a CDN image fails, the error
    // handler below falls back to the same-origin /api/image proxy once.
    return url;
  }

  function yearOf(value) {
    const match = String(value || '').match(/(?:19|20)\d{2}/);
    return match ? match[0] : '';
  }

  function fmtSize(bytes) {
    const n = Number(bytes);
    if (!Number.isFinite(n) || n <= 0) return '';
    const units = ['B', 'KB', 'MB', 'GB', 'TB'];
    let i = 0;
    let v = n;
    while (v >= 1024 && i < units.length - 1) {
      v /= 1024;
      i += 1;
    }
    return (v >= 100 || i === 0 ? Math.round(v) : v.toFixed(1)) + ' ' + units[i];
  }

  function fmtClock(value) {
    const total = Math.max(0, Math.floor(Number(value) || 0));
    const hours = Math.floor(total / 3600);
    const minutes = Math.floor((total % 3600) / 60);
    const seconds = total % 60;
    const mm = hours ? String(minutes).padStart(2, '0') : String(minutes);
    return (hours ? hours + ':' : '') + mm + ':' + String(seconds).padStart(2, '0');
  }

  function validSid(raw) {
    const sid = String(raw == null ? '' : raw);
    return /^\d+$/.test(sid) && !/^0+$/.test(sid) ? sid : null;
  }

  function subjectIdFrom(obj) {
    if (!obj || typeof obj !== 'object') return null;
    const deepLink = typeof obj.deepLink === 'string' ? obj.deepLink : '';
    if (deepLink) {
      if (/type=\/movie\/staff/.test(deepLink) || /\/movie\/staff(?:[/?&]|$)/.test(deepLink)) return null;
      const isDetail = /\/movie\/detail(?:[/?&]|$)/.test(deepLink) || /subject_type=/.test(deepLink) || /type=\/movie\/detail/.test(deepLink);
      if (isDetail) {
        const match = deepLink.match(/[?&]id=(\d+)/);
        if (match) return validSid(match[1]);
        return validSid(obj.subjectId);
      }
      if (/type=\/(post|home|live|vip|novel|game|short)/.test(deepLink)) return null;
    }
    return validSid(obj.subjectId == null ? '' : obj.subjectId);
  }

  function typeLabel(subjectType) {
    const n = Number(subjectType);
    if (n === 1) return 'Movie';
    if (n === 2) return 'Series';
    if (n === 5) return 'Short';
    return '';
  }

  function ratingOf(item) {
    const r = item && (item.imdbRatingValue || item.imdbRate);
    return r != null && Number(r) > 0 ? String(r) : '';
  }

  function isSeriesDetail(detail) {
    return Number(detail.subjectType) === 2 || Number(detail.seNum) > 0;
  }

  // ---- audio / language selection
  const AUDIO_PREF_KEY = 'somu_audio_pref';
  const AUDIO_RESUME_KEY = 'somu_audio_resume';

  function audioPref() {
    try { return localStorage.getItem(AUDIO_PREF_KEY) || ''; } catch (_) { return ''; }
  }

  function setAudioPref(name) {
    try {
      if (name) localStorage.setItem(AUDIO_PREF_KEY, String(name));
      else localStorage.removeItem(AUDIO_PREF_KEY);
    } catch (_) {}
  }

  function dubList(detail) {
    return (Array.isArray(detail && detail.dubs) ? detail.dubs : [])
      .filter((dub) => dub && validSid(dub.subjectId));
  }

  function dubLabel(dub) {
    return String((dub && (dub.lanName || dub.lanCode)) || 'Audio');
  }

  function dubIsHindi(dub) {
    return String((dub && dub.lanCode) || '').toLowerCase() === 'hi'
      || /hindi/i.test(String((dub && dub.lanName) || ''));
  }

  function audioResumeKey(title) {
    return String(title || '').replace(/\s*\[[^\]]*\]\s*/g, ' ').replace(/\s+/g, ' ').trim().toLowerCase();
  }

  // Desired audio track for a title: the user's saved language choice if that
  // title has it, otherwise Hindi dub when available, otherwise the current one.
  function preferredDubSid(detail) {
    if (!detail || typeof detail !== 'object') return '';
    const currentSid = String(detail.subjectId || '');
    const dubs = dubList(detail);
    if (!dubs.length) return '';
    const pref = audioPref();
    if (pref) {
      const want = dubs.find((dub) => dubLabel(dub).toLowerCase() === pref.toLowerCase()
        || String(dub.lanCode || '').toLowerCase() === pref.toLowerCase());
      if (want && String(want.subjectId) !== currentSid) return String(want.subjectId);
      return '';
    }
    const current = dubs.find((dub) => String(dub.subjectId) === currentSid);
    const currentIsHindi = current ? dubIsHindi(current)
      : (/hindi/i.test(String(detail.language || '')) || /\[hindi\]/i.test(String(detail.title || '')));
    if (currentIsHindi) return '';
    const hindi = dubs.find((dub) => String(dub.subjectId) !== currentSid && dubIsHindi(dub));
    return hindi ? String(hindi.subjectId) : '';
  }

  // Language chips shown on both the detail page and the watch page. Works for
  // every audio track MovieBox exposes (Original, Hindi, Tamil, Telugu, ...).
  function audioChipsHtml(detail, activeSid, baseHref, query) {
    const sid = String(activeSid || (detail && detail.subjectId) || '');
    const dubs = dubList(detail);
    let chips = '';
    if (dubs.length) {
      chips = dubs.map((dub) => {
        const label = dubLabel(dub);
        if (String(dub.subjectId) === sid) {
          return `<span class="chip active" aria-current="true">${esc(label)}</span>`;
        }
        const href = baseHref + '/' + encodeURIComponent(String(dub.subjectId)) + (query || '');
        return `<a class="chip" href="${href}" data-audio-lang="${esc(label)}">${esc(label)}</a>`;
      }).join('');
    } else {
      const lang = String((detail && detail.language) || '').split(',').map((s) => s.trim()).filter(Boolean)[0];
      const titleHindi = /\[hindi\]/i.test(String((detail && detail.title) || ''));
      const label = titleHindi ? 'Hindi' : (lang || '');
      if (label) chips = `<span class="chip active" aria-current="true">${esc(label)}</span>`;
    }
    return chips ? `<div class="audio-chips"><span class="audio-label">Audio</span>${chips}</div>` : '';
  }

  function setTitle(text) {
    document.title = text;
  }

  function isRoute(name, key, value) {
    const route = state.currentRoute;
    if (!route || route.name !== name) return false;
    if (key !== undefined && String(route[key]) !== String(value)) return false;
    return true;
  }

  let toastTimer = null;
  function toast(message) {
    const el = document.getElementById('toast');
    if (!el) return;
    el.textContent = message;
    el.classList.add('show');
    clearTimeout(toastTimer);
    toastTimer = setTimeout(() => el.classList.remove('show'), 2600);
  }

  async function api(path, params) {
    const url = new URL(path, window.location.origin);
    if (params) {
      for (const [key, value] of Object.entries(params)) {
        if (value !== undefined && value !== null && value !== '') url.searchParams.set(key, value);
      }
    }
    const response = await fetch(url, { headers: { Accept: 'application/json' } });
    const text = await response.text();
    let data = null;
    try { data = JSON.parse(text); } catch (_) { data = null; }
    if (!response.ok) {
      throw new Error((data && (data.error || data.message)) || ('Request failed (' + response.status + ')'));
    }
    if (!data || typeof data !== 'object') throw new Error('Invalid server response');
    if (data.error) throw new Error(data.error);
    if (typeof data.code === 'number' && data.code !== 0) {
      throw new Error(data.message || ('API error ' + data.code));
    }
    return data;
  }

  // Keep recent search/suggestion responses in memory for this page session so
  // repeated searches do not touch the network (and therefore use 0 server bandwidth).
  function remember(map, key, value, limit) {
    if (map.size >= limit) {
      const first = map.keys().next();
      if (!first.done) map.delete(first.value);
    }
    map.set(key, value);
    return value;
  }
  async function cachedSearch(q, page, perPage) {
    const key = String(q || '').trim().toLowerCase() + '|' + page + '|' + perPage;
    if (state.searchCache.has(key)) return state.searchCache.get(key);
    const json = await api('/api/search', { q, page, perPage });
    return remember(state.searchCache, key, json, 40);
  }
  async function cachedSuggest(q) {
    const key = String(q || '').trim().toLowerCase();
    if (state.suggestCache.has(key)) return state.suggestCache.get(key);
    const json = await api('/api/suggest', { q });
    return remember(state.suggestCache, key, json, 60);
  }

  function updateNavActive(tabId) {
    document.querySelectorAll('.nav-link').forEach((link) => {
      link.classList.toggle('active', tabId != null && String(link.dataset.tab) === String(tabId));
    });
  }

  // ------------------------------------------------------------------ motion hooks
  let revealObserver = null;

  // Fade/slide rows and panels in as they enter the viewport. Skipped when the
  // browser lacks IntersectionObserver or the user prefers reduced motion.
  function setupReveal() {
    if (REDUCED_MOTION || typeof IntersectionObserver !== 'function') return;
    if (revealObserver) revealObserver.disconnect();
    const items = Array.from(view.querySelectorAll('.rows > .row, .detail-section, .detail-hero, .watch-episodes, .search-heading'))
      .filter((el) => !el.classList.contains('reveal'));
    if (!items.length) { revealObserver = null; return; }
    const observer = new IntersectionObserver((entries) => {
      entries.forEach((entry) => {
        if (entry.isIntersecting) {
          entry.target.classList.add('is-visible');
          observer.unobserve(entry.target);
        }
      });
    }, { rootMargin: '0px 0px -4% 0px', threshold: 0.03 });
    revealObserver = observer;
    items.forEach((el) => {
      el.classList.add('reveal');
      observer.observe(el);
    });
  }

  function initHeaderMotion() {
    const header = document.getElementById('site-header');
    if (!header) return;
    const onScroll = () => {
      header.classList.toggle('is-scrolled', (window.scrollY || window.pageYOffset || 0) > 10);
    };
    window.addEventListener('scroll', onScroll, { passive: true });
    onScroll();
  }

  // ------------------------------------------------------------------ cards / rows
  function posterCard(item, options = {}) {
    const sid = subjectIdFrom(item);
    const title = String(item.title || item.name || 'Untitled');
    const cover = imgUrl(item.cover) || imgUrl(item.image);
    const corner = item.corner || item.tag || '';
    const tag = options.tag || (corner ? String(corner) : '');
    const rating = ratingOf(item);
    const year = yearOf(item.releaseDate);
    const tLabel = options.typeText != null ? options.typeText : typeLabel(item.subjectType);
    const meta = [year, tLabel].filter(Boolean).join(' · ');
    const initial = title.trim().charAt(0).toUpperCase() || '?';
    const rank = Number(options.rank) > 0 ? Number(options.rank) : 0;
    const inner = `
      <div class="poster">
        <div class="poster-fallback">${esc(initial)}</div>
        ${cover ? `<img src="${esc(cover)}" alt="${esc(title)} poster" loading="lazy" referrerpolicy="no-referrer">` : ''}
        ${tag ? `<span class="poster-badge">${esc(tag)}</span>` : ''}
        ${rating ? `<span class="poster-rating">★ ${esc(rating)}</span>` : ''}
        ${rank ? `<span class="poster-rank">#${rank}</span>` : ''}
      </div>
      <div class="card-title">${esc(title)}</div>
      ${meta ? `<div class="card-meta">${esc(meta)}</div>` : ''}
    `;
    if (!sid || options.noLink) return `<div class="poster-card">${inner}</div>`;
    return `<a class="poster-card" href="#/detail/${esc(sid)}" aria-label="${esc(title)}">${inner}</a>`;
  }

  function landscapeCard(entry) {
    const sid = subjectIdFrom(entry);
    const title = entry.content || entry.title || (entry.subject && entry.subject.title) || '';
    const img = imgUrl(entry.image) || imgUrl(entry.subject && entry.subject.cover);
    const subjectTitle = entry.subject && entry.subject.title;
    const sub = subjectTitle && entry.content && entry.content !== subjectTitle
      ? subjectTitle
      : typeLabel(entry.subject && entry.subject.subjectType);
    const initial = String(title || '?').trim().charAt(0).toUpperCase() || '?';
    const inner = `
      ${img ? `<img src="${esc(img)}" alt="${esc(title || 'Featured')}" loading="lazy" referrerpolicy="no-referrer">` : `<div class="landscape-fallback">${esc(initial)}</div>`}
      <div class="landscape-caption">
        <div class="landscape-title">${esc(title || 'Untitled')}</div>
        ${sub ? `<div class="landscape-sub">${esc(sub)}</div>` : ''}
      </div>
    `;
    if (!sid) return `<div class="landscape-card is-static">${inner}</div>`;
    return `<a class="landscape-card" href="#/detail/${esc(sid)}" aria-label="${esc(title || 'Untitled')}">${inner}</a>`;
  }

  function buildPosterRow(title, subjects, options = {}) {
    if (!Array.isArray(subjects) || !subjects.length) return '';
    const cards = subjects.map((subject) => posterCard(subject, options)).join('');
    const label = title || 'Untitled';
    return `
      <section class="row">
        <div class="row-head"><h2 class="row-title">${esc(label)}</h2></div>
        <div class="row-scroller-wrap">
          <button class="scroll-btn prev" type="button" data-dir="-1" aria-label="Scroll ${esc(label)} left">‹</button>
          <div class="scroller">${cards}</div>
          <button class="scroll-btn next" type="button" data-dir="1" aria-label="Scroll ${esc(label)} right">›</button>
        </div>
      </section>`;
  }

  function buildCustomRow(title, entries) {
    if (!Array.isArray(entries) || !entries.length) return '';
    const usable = entries.filter((entry) => entry && subjectIdFrom(entry));
    if (!usable.length) return '';

    const images = usable
      .map((entry) => entry.image || (entry.subject && entry.subject.cover) || {})
      .filter((media) => media && media.width && media.height);
    const landscape = images.length > 0 && images.filter((media) => media.width > media.height * 1.25).length >= images.length / 2;
    let cards;
    if (landscape) {
      cards = usable.map((entry) => landscapeCard(entry)).join('');
    } else {
      cards = usable.map((entry) => posterCard({
        subjectId: subjectIdFrom(entry),
        title: entry.content || (entry.subject && entry.subject.title) || entry.title || 'Untitled',
        cover: entry.image || (entry.subject && entry.subject.cover) || null,
        subjectType: entry.subject && entry.subject.subjectType,
        releaseDate: (entry.subject && entry.subject.releaseDate) || '',
        corner: entry.corner || (entry.subject && entry.subject.corner) || '',
        imdbRatingValue: (entry.subject && entry.subject.imdbRatingValue) || entry.imdbRatingValue || '',
      })).join('');
    }
    const label = title || 'Featured';
    return `
      <section class="row">
        <div class="row-head"><h2 class="row-title">${esc(label)}</h2></div>
        <div class="row-scroller-wrap">
          <button class="scroll-btn prev" type="button" data-dir="-1" aria-label="Scroll ${esc(label)} left">‹</button>
          <div class="scroller">${cards}</div>
          <button class="scroll-btn next" type="button" data-dir="1" aria-label="Scroll ${esc(label)} right">›</button>
        </div>
      </section>`;
  }

  function buildRankingRow(item, rowId) {
    const groups = ((item.rankingListData && item.rankingListData.items) || [])
      .filter((group) => group && Array.isArray(group.subjects) && group.subjects.length);
    if (!groups.length) return '';
    state.rankings.set(rowId, groups);
    const chips = groups.map((group, index) => {
      const label = group.title || ('List ' + (index + 1));
      return `<button class="chip ${index === 0 ? 'active' : ''}" type="button" role="tab" aria-selected="${index === 0 ? 'true' : 'false'}" data-action="ranking" data-row="${esc(rowId)}" data-group="${index}">${esc(label)}</button>`;
    }).join('');
    const cards = groups[0].subjects.map((subject, index) => posterCard(subject, { rank: index + 1 })).join('');
    const label = item.title || 'Trending';
    return `
      <section class="row ranking-card" data-ranking-row="${esc(rowId)}">
        <div class="row-head"><h2 class="row-title">${esc(label)}</h2></div>
        <div class="ranking-chips" role="tablist" aria-label="${esc(label)}">${chips}</div>
        <div class="row-scroller-wrap">
          <button class="scroll-btn prev" type="button" data-dir="-1" aria-label="Scroll ${esc(label)} left">‹</button>
          <div class="scroller">${cards}</div>
          <button class="scroll-btn next" type="button" data-dir="1" aria-label="Scroll ${esc(label)} right">›</button>
        </div>
      </section>`;
  }

  function selectRanking(rowId, groupIndex, chip) {
    const groups = state.rankings.get(rowId);
    if (!groups || !groups[groupIndex]) return;
    const section = view.querySelector('[data-ranking-row="' + rowId + '"]');
    if (!section) return;
    section.querySelectorAll('.chip[data-action="ranking"]').forEach((btn) => {
      const on = btn === chip;
      btn.classList.toggle('active', on);
      btn.setAttribute('aria-selected', on ? 'true' : 'false');
    });
    const scroller = section.querySelector('.scroller');
    if (!scroller) return;
    scroller.innerHTML = groups[groupIndex].subjects.map((subject, index) => posterCard(subject, { rank: index + 1 })).join('');
    scroller.scrollLeft = 0;
  }

  // ------------------------------------------------------------------ home
  function homeSkeleton(label) {
    const cards = Array.from({ length: 6 }, () => '<div class="sk sk-card"></div>').join('');
    view.innerHTML = `
      <div class="page">
        <div class="skeleton-note"><span class="spinner"></span> Loading ${esc(label || 'home')}…</div>
        <div class="home-skeleton" aria-hidden="true">
          <div class="sk sk-hero"></div>
          <div class="sk sk-title"></div>
          <div class="sk-row">${cards}</div>
          <div class="sk sk-title"></div>
          <div class="sk-row">${cards}</div>
        </div>
      </div>`;
  }

  function buildHero(banners) {
    const slides = banners.map((banner, index) => {
      const image = imgUrl(banner.image);
      const subject = banner.subject && typeof banner.subject === 'object' ? banner.subject : null;
      const sid = subjectIdFrom(banner) || subjectIdFrom(subject);
      const title = banner.content || (subject && subject.title) || 'Featured';
      const subjectType = subject ? Number(subject.subjectType) : 0;
      const metaBits = [];
      if (subjectType === 1) metaBits.push('Movie');
      else if (subjectType === 2) metaBits.push('Series');
      if (ratingOf(subject)) metaBits.push('★ ' + ratingOf(subject));
      const year = yearOf(subject && subject.releaseDate);
      if (year) metaBits.push(year);
      const genres = String((subject && subject.genre) || '').split(',').map((g) => g.trim()).filter(Boolean).slice(0, 2);
      if (genres.length) metaBits.push(genres.join(' · '));
      const kicker = subjectType === 2 ? 'Featured Series' : subjectType === 1 ? 'Featured Movie' : 'Featured';
      const metaHtml = metaBits.map((bit, i) => (i ? '<span class="dot">•</span>' : '') + '<span>' + esc(bit) + '</span>').join('');
      let action = '';
      if (sid) {
        if (subjectType === 1) {
          action = `<div class="hero-actions"><a class="btn btn-primary" href="#/watch/${esc(sid)}?se=0&ep=0">${ICON_PLAY} Watch Now</a><a class="btn btn-glass" href="#/detail/${esc(sid)}">Details</a></div>`;
        } else {
          action = `<div class="hero-actions"><a class="btn btn-primary" href="#/detail/${esc(sid)}">${ICON_PLAY} Watch Now</a></div>`;
        }
      }
      return `
        <div class="hero-slide ${index === 0 ? 'active' : ''}" data-slide="${index}" role="group" aria-roledescription="slide" aria-label="${index + 1} of ${banners.length}" aria-hidden="${index === 0 ? 'false' : 'true'}">
          <img class="hero-bg" src="${esc(image)}" alt="${esc(title)}" ${index === 0 ? '' : 'loading="lazy"'} referrerpolicy="no-referrer">
          <div class="hero-content">
            <span class="hero-kicker">${esc(kicker)}</span>
            <h2 class="hero-title">${esc(title)}</h2>
            ${metaHtml ? `<div class="hero-meta">${metaHtml}</div>` : ''}
            ${action}
          </div>
        </div>`;
    }).join('');
    const dots = banners.length > 1
      ? `<div class="hero-dots" role="tablist" aria-label="Featured slides">${banners.map((banner, i) => `<button class="hero-dot ${i === 0 ? 'active' : ''}" type="button" data-action="hero-dot" data-slide="${i}" aria-label="Go to slide ${i + 1}" aria-current="${i === 0 ? 'true' : 'false'}"></button>`).join('')}</div>`
      : '';
    return `<section class="hero" aria-roledescription="carousel" aria-label="Featured">${slides}${dots}</section>`;
  }

  function setupHero(banners) {
    const hero = view.querySelector('.hero');
    if (!hero) return;
    state.hero = { index: 0, count: banners.length, timer: null };
    const slides = Array.from(hero.querySelectorAll('.hero-slide'));
    const dots = Array.from(hero.querySelectorAll('.hero-dot'));

    function show(next, resetTimer = true) {
      const current = state.hero;
      if (!current || !slides.length) return;
      const idx = ((next % current.count) + current.count) % current.count;
      current.index = idx;
      slides.forEach((slide, i) => {
        const on = i === idx;
        slide.classList.toggle('active', on);
        slide.setAttribute('aria-hidden', on ? 'false' : 'true');
      });
      dots.forEach((dot, i) => {
        const on = i === idx;
        dot.classList.toggle('active', on);
        dot.setAttribute('aria-current', on ? 'true' : 'false');
      });
      if (resetTimer) startTimer();
    }

    function startTimer() {
      const current = state.hero;
      if (!current) return;
      if (current.timer) clearInterval(current.timer);
      if (current.count > 1 && !REDUCED_MOTION) {
        current.timer = setInterval(() => {
          const live = state.hero;
          if (live) show(live.index + 1, false);
        }, 6000);
      }
    }

    hero.addEventListener('click', (event) => {
      const dot = event.target.closest('[data-action="hero-dot"]');
      if (!dot) return;
      show(Number(dot.dataset.slide));
    });

    let touchX = null;
    hero.addEventListener('touchstart', (event) => {
      touchX = event.touches && event.touches[0] ? event.touches[0].clientX : null;
    }, { passive: true });
    hero.addEventListener('touchend', (event) => {
      if (touchX == null) return;
      const end = event.changedTouches && event.changedTouches[0] ? event.changedTouches[0].clientX : touchX;
      const dx = end - touchX;
      touchX = null;
      if (Math.abs(dx) < 45 || !state.hero) return;
      show(state.hero.index + (dx < 0 ? 1 : -1));
    }, { passive: true });

    startTimer();
  }

  function stopHero() {
    if (state.hero && state.hero.timer) clearInterval(state.hero.timer);
    state.hero = null;
  }

  function renderHomeData(tabId, data) {
    stopHero();
    state.rankings = new Map();
    const items = Array.isArray(data.items) ? data.items : [];
    const bannerItem = items.find((item) => item && item.type === 'BANNER'
      && item.banner && Array.isArray(item.banner.banners)
      && item.banner.banners.some((banner) => imgUrl(banner && banner.image)));
    const banners = bannerItem
      ? bannerItem.banner.banners.filter((banner) => imgUrl(banner && banner.image)).slice(0, 12)
      : [];

    let sections = '';
    let rankIndex = 0;
    for (const item of items) {
      if (!item || typeof item !== 'object') continue;
      if (item.type === 'SUBJECTS_MOVIE') {
        sections += buildPosterRow(item.title, item.subjects || []);
      } else if (item.type === 'APPOINTMENT_LIST') {
        sections += buildPosterRow(item.title, item.subjects || [], { tag: 'Coming soon' });
      } else if (item.type === 'RANKING_LIST_MULTI_TAB') {
        sections += buildRankingRow(item, 'rank-' + (rankIndex++));
      } else if (item.type === 'CUSTOM') {
        sections += buildCustomRow(item.title, (item.customData && item.customData.items) || []);
      }
    }

    const heroHtml = banners.length ? buildHero(banners) : '';
    const content = sections || `
      <div class="empty-state">
        <div class="state-icon">∅</div>
        <h2>Nothing here yet</h2>
        <p>This tab has no rows that the web client can show. Try the Movies or TV Shows tab instead.</p>
      </div>`;
    view.innerHTML = `<div class="page home-page">${heroHtml}<div class="rows">${content}</div></div>`;
    if (banners.length) setupHero(banners);
    setupReveal();
  }

  async function renderHome(tabId) {
    const cached = state.homeCache.get(tabId);
    if (cached && Date.now() - cached.at < 5 * 60 * 1000) {
      renderHomeData(tabId, cached.data);
      return;
    }
    homeSkeleton(TABS[String(tabId)] || 'this tab');
    try {
      const json = await api('/api/home', { tabId, page: 1 });
      const data = json.data || {};
      state.homeCache.set(tabId, { at: Date.now(), data });
      if (isRoute('home', 'tabId', tabId)) renderHomeData(tabId, data);
    } catch (err) {
      if (isRoute('home', 'tabId', tabId)) {
        renderErrorState('Could not load this tab. ' + err.message, () => renderHome(tabId));
      }
    }
  }

  function renderErrorState(message, retry) {
    view.innerHTML = `
      <div class="page">
        <div class="error-state">
          <div class="state-icon">!</div>
          <h2>Something went wrong</h2>
          <p>${esc(message)}</p>
          <button class="btn btn-primary" type="button" id="retry-btn">Try again</button>
        </div>
      </div>`;
    const button = document.getElementById('retry-btn');
    if (button && typeof retry === 'function') button.addEventListener('click', retry);
    setupReveal();
  }

  // ------------------------------------------------------------------ detail
  function detailSkeleton() {
    view.innerHTML = `
      <div class="page detail-page">
        <div class="skeleton-wrap" aria-hidden="true">
          <div class="sk sk-back"></div>
          <div class="sk sk-detail"></div>
          <div class="sk sk-title"></div>
          <div class="sk sk-line"></div>
          <div class="sk sk-line short"></div>
        </div>
      </div>`;
  }

  function renderDetailEpisodes(seasons, sid, selectedIndex, hasResource) {
    const grid = document.getElementById('episode-grid');
    const season = seasons[selectedIndex];
    if (!grid || !season) return;
    const maxEp = Math.max(0, Number(season.maxEp) || 0);
    if (!maxEp) {
      grid.innerHTML = '<p class="episode-empty">No episodes listed for this season.</p>';
      return;
    }
    let html = '';
    for (let ep = 1; ep <= maxEp; ep += 1) {
      if (hasResource) {
        html += `<a class="episode-btn" href="#/watch/${esc(sid)}?se=${esc(season.se)}&ep=${ep}" aria-label="Season ${esc(season.se)} episode ${ep}">${ep}</a>`;
      } else {
        html += `<span class="episode-btn disabled">${ep}</span>`;
      }
    }
    grid.innerHTML = html;
  }

  function renderDetailData(detail, seasons) {
    const sid = String(detail.subjectId || '');
    const title = detail.title || 'Untitled';
    setTitle(title + ' · SOMU MOVIE BOX');
    const cover = imgUrl(detail.cover);
    const backdrop = imgUrl(detail.stills) || imgUrl(detail.trailer && detail.trailer.cover) || cover;
    const usableSeasons = (Array.isArray(seasons) ? seasons : []).filter((season) => Number(season.maxEp) > 0);
    const isSeries = isSeriesDetail(detail) || usableSeasons.length > 0;
    const hasResource = detail.hasResource !== false;
    const typeText = isSeries ? 'TV Series' : (typeLabel(detail.subjectType) || 'Movie');

    const meta = [];
    if (yearOf(detail.releaseDate)) meta.push(`<span class="meta-pill">${esc(yearOf(detail.releaseDate))}</span>`);
    if (detail.duration) meta.push(`<span class="meta-pill">${esc(detail.duration)}</span>`);
    if (ratingOf(detail)) meta.push(`<span class="meta-pill rating">★ ${esc(ratingOf(detail))}</span>`);
    if (detail.contentRating) meta.push(`<span class="meta-pill">${esc(detail.contentRating)}</span>`);
    meta.push(`<span class="meta-pill type">${esc(typeText)}</span>`);

    const genres = String(detail.genre || '').split(',').map((genre) => genre.trim()).filter(Boolean).slice(0, 8);
    const genreHtml = genres.map((genre) => `<span class="genre-tag">${esc(genre)}</span>`).join('');

    let playHtml = '';
    if (isSeries) {
      const firstSeason = usableSeasons[0];
      if (firstSeason && hasResource) {
        playHtml = `<a class="btn btn-primary" href="#/watch/${esc(sid)}?se=${esc(firstSeason.se)}&ep=1">${ICON_PLAY} Play S${esc(firstSeason.se)} E1</a>`;
      } else {
        playHtml = `<button class="btn btn-primary" type="button" disabled>${firstSeason ? 'Not available yet' : 'No episodes found'}</button>`;
      }
    } else if (hasResource) {
      playHtml = `<a class="btn btn-primary" href="#/watch/${esc(sid)}?se=0&ep=0">${ICON_PLAY} Play Movie</a>`;
    } else {
      playHtml = '<button class="btn btn-primary" type="button" disabled>Not available yet</button>';
    }

    const similarQuery = String(title).replace(/\s*\[[^\]]*\]\s*/g, ' ').replace(/\s+/g, ' ').trim() || title;
    const moreLink = `<a class="btn btn-ghost" href="#/search?q=${encodeURIComponent(similarQuery)}">More Like This</a>`;

    const audioHtml = audioChipsHtml(detail, sid, '#/detail', '');

    const staff = (Array.isArray(detail.staffList) ? detail.staffList : [])
      .filter((member) => member && member.name)
      .slice(0, 16);
    const staffHtml = staff.length ? `
      <section class="detail-section">
        <div class="detail-section-head"><h2>Cast &amp; crew</h2></div>
        <div class="cast-row">
          ${staff.map((member) => {
            const avatar = imgUrl(member.avatarUrl);
            const initial = String(member.name || '?').trim().charAt(0).toUpperCase() || '?';
            const role = member.character || (Number(member.staffType) === 2 ? 'Director' : 'Crew');
            return `
              <div class="cast-card">
                <div class="cast-avatar">
                  <span class="cast-initial">${esc(initial)}</span>
                  ${avatar ? `<img src="${esc(avatar)}" alt="${esc(member.name)}" loading="lazy" referrerpolicy="no-referrer">` : ''}
                </div>
                <div class="cast-name">${esc(member.name)}</div>
                ${role ? `<div class="cast-role">${esc(role)}</div>` : ''}
              </div>`;
          }).join('')}
        </div>
      </section>` : '';

    let episodeHtml = '';
    if (usableSeasons.length) {
      const firstIndex = Math.max(0, usableSeasons.findIndex((season) => Number(season.maxEp) > 0));
      const selectOptions = usableSeasons.map((season, index) => `<option value="${index}" ${index === firstIndex ? 'selected' : ''}>Season ${esc(season.se)} · ${esc(season.maxEp)} eps</option>`).join('');
      episodeHtml = `
        <section class="detail-section episode-panel">
          <div class="episode-head">
            <h2>Episodes</h2>
            <div class="season-row">
              <label for="season-select">Season</label>
              <div class="select-wrap"><select id="season-select" aria-label="Select season">${selectOptions}</select></div>
            </div>
          </div>
          <div class="episode-grid" id="episode-grid"></div>
          <p class="note">Pick an episode to stream. Audio language can be changed with the Audio chips above.</p>
        </section>`;
    }

    view.innerHTML = `
      <div class="page detail-page">
        <a class="back-link" href="#/home/${esc(state.lastTabId || 1)}">← Back to browse</a>
        <section class="detail-hero">
          <div class="detail-backdrop" aria-hidden="true">${backdrop ? `<img src="${esc(backdrop)}" alt="" referrerpolicy="no-referrer">` : ''}</div>
          <div class="detail-content">
            <div class="detail-poster">
              <div class="poster-fallback">${esc(title.trim().charAt(0).toUpperCase() || '?')}</div>
              ${cover ? `<img src="${esc(cover)}" alt="${esc(title)} poster" referrerpolicy="no-referrer">` : ''}
            </div>
            <div class="detail-info">
              <h1 class="detail-title">${esc(title)}</h1>
              <div class="detail-meta">${meta.join('')}</div>
              ${genreHtml ? `<div class="detail-genres">${genreHtml}</div>` : ''}
              ${detail.description ? `<p class="detail-desc">${esc(detail.description)}</p>` : ''}
              <div class="detail-actions">${playHtml}${moreLink}</div>
              ${audioHtml}
            </div>
          </div>
        </section>
        ${episodeHtml}
        ${staffHtml}
        <p class="note">Streams are served through this local app. If a stream link expires, reopen the episode to get a fresh one.</p>
      </div>`;

    if (usableSeasons.length) {
      const select = document.getElementById('season-select');
      const initialIndex = Math.max(0, usableSeasons.findIndex((season) => Number(season.maxEp) > 0));
      renderDetailEpisodes(usableSeasons, sid, initialIndex, hasResource);
      if (select) {
        select.addEventListener('change', () => {
          renderDetailEpisodes(usableSeasons, sid, Number(select.value) || 0, hasResource);
        });
      }
    }
    setupReveal();
  }

  async function renderDetail(sid) {
    setTitle('Loading… · SOMU MOVIE BOX');
    detailSkeleton();
    try {
      const detailJson = await api('/api/detail', { id: sid });
      if (!isRoute('detail', 'id', sid)) return;
      const detail = detailJson.data || {};
      const autoHindi = preferredDubSid(detail);
      if (autoHindi) {
        location.replace('#/detail/' + encodeURIComponent(autoHindi));
        return;
      }
      let seasons = [];
      if (isSeriesDetail(detail)) {
        try {
          const seasonJson = await api('/api/season', { id: sid });
          seasons = (seasonJson.data && Array.isArray(seasonJson.data.seasons)) ? seasonJson.data.seasons : [];
        } catch (_) {
          seasons = [];
        }
        if (!isRoute('detail', 'id', sid)) return;
      }
      state.detail = { sid, detail, seasons };
      renderDetailData(detail, seasons);
    } catch (err) {
      if (isRoute('detail', 'id', sid)) {
        setTitle('Something went wrong · SOMU MOVIE BOX');
        renderErrorState('Could not load this title. ' + err.message, () => renderDetail(sid));
      }
    }
  }

  // ------------------------------------------------------------------ search
  function showSearchLanding() {
    state.search.token += 1;
    state.search.q = '';
    state.search.loading = false;
    setTitle('Search · SOMU MOVIE BOX');
    const chips = POPULAR_SEARCHES.map((term) => `<button class="chip" type="button" data-search-term="${esc(term)}">${esc(term)}</button>`).join('');
    view.innerHTML = `
      <div class="page search-page">
        <div class="empty-state search-landing">
          <img class="landing-logo" src="/static/logo.png?v=20261237" alt="SOMU MOVIE BOX" width="168" height="160">
          <span class="landing-kicker">WATCH • STREAM • ENJOY</span>
          <h2>Find something great to watch</h2>
          <p>Search movies, TV series and anime across the SOMU MOVIE BOX library, or start with a popular pick below.</p>
          <div class="search-suggestions">${chips}</div>
        </div>
      </div>`;
    setupReveal();
  }

  function renderSearch(q) {
    if (!q) {
      showSearchLanding();
      return;
    }
    setTitle('Search: ' + q + ' · SOMU MOVIE BOX');
    const token = state.search.token + 1;
    state.search = { token, q, page: 0, nextPage: null, hasMore: false, loading: false };
    view.innerHTML = `
      <div class="page search-page">
        <div class="search-heading">
          <h1>Search results</h1>
          <p id="search-summary">Searching for “${esc(q)}”…</p>
        </div>
        <div class="results-grid" id="results-grid" aria-live="polite"></div>
        <div class="load-more-wrap" id="search-footer"></div>
      </div>`;
    setupReveal();
    loadSearchPage(q, 1, false);
  }

  function searchErrorMarkup(message, retryLabel) {
    return `
      <div class="error-state search-empty">
        <div class="state-icon">!</div>
        <h2>Search failed</h2>
        <p>${esc(message)}</p>
        <button class="btn btn-primary btn-small" type="button" id="search-retry-btn">${esc(retryLabel || 'Try again')}</button>
      </div>`;
  }

  function searchEmptyMarkup(q) {
    const chips = POPULAR_SEARCHES.slice(0, 6).map((term) => `<button class="chip" type="button" data-search-term="${esc(term)}">${esc(term)}</button>`).join('');
    return `
      <div class="empty-state search-empty">
        <div class="state-icon">?</div>
        <h2>No results for “${esc(q)}”</h2>
        <p>Check the spelling or try a shorter title.</p>
        <div class="search-suggestions">${chips}</div>
      </div>`;
  }

  async function loadSearchPage(q, page, append) {
    const s = state.search;
    if (s.loading || s.q !== q) return;
    const grid = document.getElementById('results-grid');
    const footer = document.getElementById('search-footer');
    if (!grid || !footer) return;
    s.loading = true;
    const skeleton = Array.from({ length: 12 }, () => '<div class="sk sk-card" aria-hidden="true"></div>').join('');
    if (!append) {
      grid.innerHTML = skeleton;
      footer.innerHTML = '';
    } else {
      footer.innerHTML = '<span class="spinner"></span><span class="status-text">Loading more…</span>';
    }

    try {
      const json = await cachedSearch(q, page, 20);
      if (s.token !== state.search.token || !grid.isConnected) return;
      const data = json.data || {};
      const items = Array.isArray(data.items) ? data.items : [];
      const pager = data.pager || {};
      const totalRaw = pager.totalCount != null ? Number(pager.totalCount) : null;
      const total = Number.isFinite(totalRaw) ? totalRaw : null;
      const nextRaw = Number(pager.nextPage);
      s.page = page;
      s.nextPage = Number.isFinite(nextRaw) && nextRaw > page ? nextRaw : page + 1;
      s.hasMore = Boolean(pager.hasMore) && items.length > 0;

      if (!append) {
        grid.innerHTML = items.map((item) => posterCard(item)).join('');
        if (!items.length) grid.innerHTML = '';
      } else {
        grid.insertAdjacentHTML('beforeend', items.map((item) => posterCard(item)).join(''));
      }

      // Fuzzy search can return more cards than pager.totalCount claims; never
      // show a number smaller than what the user can actually see.
      const shown = grid.querySelectorAll('.poster-card').length;
      const count = Math.max(total != null ? total : 0, shown);
      const summary = document.getElementById('search-summary');
      if (summary) summary.textContent = `${count} result${count === 1 ? '' : 's'} for “${q}”`;

      if (!items.length && !append) {
        footer.innerHTML = searchEmptyMarkup(q);
      } else if (s.hasMore) {
        footer.innerHTML = '<button class="btn btn-ghost" type="button" id="load-more-btn">Load more</button>';
        const button = document.getElementById('load-more-btn');
        if (button) {
          button.addEventListener('click', () => {
            const current = state.search;
            if (current.loading) return;
            loadSearchPage(q, current.nextPage || current.page + 1, true);
          });
        }
      } else {
        const suffix = ` · ${count} result${count === 1 ? '' : 's'}`;
        footer.innerHTML = `<span class="status-text">You've reached the end${suffix}</span>`;
      }
    } catch (err) {
      if (s.token !== state.search.token || !grid.isConnected) return;
      if (!append) {
        grid.innerHTML = '';
        const summary = document.getElementById('search-summary');
        if (summary) summary.textContent = `Could not search for “${q}”`;
        footer.innerHTML = searchErrorMarkup(err.message, 'Try again');
        const button = document.getElementById('search-retry-btn');
        if (button) {
          button.addEventListener('click', () => {
            s.loading = false;
            loadSearchPage(q, page, false);
          });
        }
      } else {
        footer.innerHTML = '<span class="status-text">Could not load more results.</span><button class="btn btn-ghost btn-small" type="button" id="load-more-btn">Retry</button>';
        const button = document.getElementById('load-more-btn');
        if (button) button.addEventListener('click', () => loadSearchPage(q, page, true));
        toast('Could not load more results');
      }
    } finally {
      if (state.search === s) s.loading = false;
    }
  }

  // ------------------------------------------------------------------ search suggestions
  function hideSuggestions() {
    suggestionsEl.hidden = true;
    suggestionsEl.innerHTML = '';
    searchInput.setAttribute('aria-expanded', 'false');
  }

  function showSuggestions(words) {
    if (!words.length) {
      hideSuggestions();
      return;
    }
    suggestionsEl.innerHTML = words.map((word) => `
      <button class="suggestion-item" type="button" role="option" data-suggestion="${esc(word)}">
        <span class="suggestion-word">${esc(word)}</span>
        <span class="suggestion-kind">Search</span>
      </button>`).join('');
    suggestionsEl.hidden = false;
    searchInput.setAttribute('aria-expanded', 'true');
  }

  async function fetchSuggestions(q) {
    const seq = ++state.suggestSeq;
    try {
      const json = await cachedSuggest(q);
      if (seq !== state.suggestSeq) return;
      const items = json.data && Array.isArray(json.data.items) ? json.data.items : [];
      const seen = new Set();
      const words = [];
      for (const item of items) {
        const word = String((item && item.word) || '').trim();
        if (!word || seen.has(word.toLowerCase())) continue;
        seen.add(word.toLowerCase());
        words.push(word);
        if (words.length >= 8) break;
      }
      if (seq === state.suggestSeq && document.activeElement === searchInput) showSuggestions(words);
    } catch (_) {
      // Suggestions are optional; ignore failures.
    }
  }

  function submitSearch(raw) {
    const q = String(raw || '').trim();
    if (!q) return;
    hideSuggestions();
    if (document.activeElement === searchInput) searchInput.blur();
    searchInput.value = q;
    searchClear.hidden = false;
    const target = '#/search?q=' + encodeURIComponent(q);
    if (location.hash === target) route();
    else location.hash = target;
  }

  searchInput.addEventListener('input', () => {
    const q = searchInput.value.trim();
    searchClear.hidden = searchInput.value.length === 0;
    clearTimeout(state.suggestTimer);
    if (q.length < 2) {
      state.suggestSeq += 1;
      hideSuggestions();
      return;
    }
    state.suggestTimer = setTimeout(() => fetchSuggestions(searchInput.value.trim()), 260);
  });

  searchInput.addEventListener('keydown', (event) => {
    if (event.key === 'Enter') {
      event.preventDefault();
      const q = searchInput.value.trim();
      if (q) submitSearch(q);
    } else if (event.key === 'Escape') {
      hideSuggestions();
      searchInput.blur();
    } else if (event.key === 'ArrowDown') {
      const first = suggestionsEl.querySelector('.suggestion-item');
      if (first && !suggestionsEl.hidden) {
        event.preventDefault();
        first.focus();
      }
    }
  });

  searchClear.addEventListener('click', () => {
    searchInput.value = '';
    searchClear.hidden = true;
    state.suggestSeq += 1;
    clearTimeout(state.suggestTimer);
    hideSuggestions();
    searchInput.focus();
  });

  suggestionsEl.addEventListener('click', (event) => {
    const button = event.target.closest('.suggestion-item');
    if (!button) return;
    submitSearch(button.dataset.suggestion || button.textContent || '');
  });

  suggestionsEl.addEventListener('keydown', (event) => {
    if (event.key === 'Escape') {
      hideSuggestions();
      searchInput.focus();
    } else if (event.key === 'ArrowUp' && event.target.classList.contains('suggestion-item')) {
      event.preventDefault();
      searchInput.focus();
    }
  });

  document.addEventListener('click', (event) => {
    const target = event.target instanceof Element ? event.target : null;
    const audioLink = target ? target.closest('[data-audio-lang]') : null;
    if (audioLink) {
      setAudioPref(audioLink.dataset.audioLang || '');
      if (state.currentRoute && state.currentRoute.name === 'watch' && state.watch) {
        const video = document.getElementById('player');
        try {
          sessionStorage.setItem(AUDIO_RESUME_KEY, JSON.stringify({
            key: audioResumeKey(state.watch.detail && state.watch.detail.title),
            se: state.watch.se,
            ep: state.watch.ep,
            t: video ? (video.currentTime || 0) : 0,
            play: video ? (!video.paused && !video.ended) : false,
            at: Date.now(),
          }));
        } catch (_) {}
      }
    }
    if (!event.target.closest('#search-box')) hideSuggestions();
  });

  // ------------------------------------------------------------------ watch
  function watchSkeleton() {
    view.innerHTML = `
      <div class="page watch-page">
        <div class="skeleton-wrap" aria-hidden="true">
          <div class="sk sk-back"></div>
          <div class="sk sk-title"></div>
          <div class="sk sk-line short"></div>
          <div class="sk sk-player"></div>
        </div>
      </div>`;
  }

  function normalizeStreams(list) {
    return (Array.isArray(list) ? list : [])
      .filter((stream) => stream && typeof stream === 'object' && stream.url)
      .map((stream) => {
        const resolutionText = String(stream.resolutions || '').trim();
        let resolution = parseInt(resolutionText.split(',')[0], 10);
        if (!Number.isFinite(resolution) || resolution <= 0) resolution = 0;
        return { ...stream, resolution };
      })
      .sort((a, b) => b.resolution - a.resolution);
  }

  // MovieBox serves a 23s "This version will be discontinued soon" notice clip
  // as a fallback stream when the play request is stale/rejected. Never leave
  // that notice playing: detect it and fetch fresh full-quality sources once.
  function isUpgradeNoticeStream(stream, video) {
    if (!stream) return false;
    const url = String(stream.url || '');
    if (url.includes('80da52722ee7de7a4303290af6783424')) return true;
    const size = Number(stream.size) || 0;
    if (size === 824720) return true;
    const dur = video ? Number(video.duration) : 0;
    const w = state.watch;
    return !!(w && w.streams && w.streams.length === 1 && !stream.resolution
      && Number.isFinite(dur) && dur > 0 && dur <= 35 && size > 0 && size < 2000000);
  }

  function streamInfoHtml(w) {
    const stream = w.streams[w.index];
    if (!stream) return '';
    const bits = [];
    if (stream.resolution) bits.push(stream.resolution + 'p');
    bits.push(stream.format || 'MP4');
    if (stream.codecName) bits.push(String(stream.codecName).toUpperCase());
    if (stream.size) {
      const size = fmtSize(stream.size);
      if (size) bits.push(size);
    }
    return bits.map((bit) => `<span>${esc(bit)}</span>`).join('');
  }

  function setPlayerOverlay(title, body, options = {}) {
    const overlay = document.getElementById('player-overlay');
    if (!overlay) return;
    overlay.innerHTML = `
      <h3>${esc(title)}</h3>
      ${body ? `<p>${esc(body)}</p>` : ''}
      ${options.spinner ? '<span class="spinner"></span>' : ''}
      ${options.refresh ? '<button class="btn btn-primary btn-small" type="button" id="overlay-refresh">Refresh stream</button>' : ''}`;
    overlay.hidden = false;
    const button = overlay.querySelector('#overlay-refresh');
    if (button) button.addEventListener('click', refreshWatchSources);
  }

  function hidePlayerOverlay() {
    const overlay = document.getElementById('player-overlay');
    if (overlay) overlay.hidden = true;
  }

  function stopPlayer() {
    if (state.playerCleanup) {
      try { state.playerCleanup(); } catch (_) {}
      state.playerCleanup = null;
    }
    document.documentElement.classList.remove('player-fullscreen-open');
    document.body.classList.remove('player-fullscreen-open');
    const video = document.getElementById('player');
    if (video) {
      try {
        if (document.fullscreenElement || document.webkitFullscreenElement) {
          const exit = document.exitFullscreen || document.webkitExitFullscreen;
          if (exit) {
            const result = exit.call(document);
            if (result && typeof result.catch === 'function') result.catch(() => {});
          }
        }
        video.pause();
        video.removeAttribute('src');
        video.querySelectorAll('track').forEach((track) => track.remove());
        video.load();
      } catch (_) {}
    }
    state.watch = null;
  }

  function updateMediaSession(w, stream) {
    if (!('mediaSession' in navigator) || typeof MediaMetadata === 'undefined') return;
    try {
      const d = w.detail || {};
      const cover = imgUrl(d.cover);
      let artworkSrc = '';
      if (cover) {
        try { artworkSrc = new URL(cover, window.location.origin).href; } catch (_) { artworkSrc = cover; }
      }
      navigator.mediaSession.metadata = new MediaMetadata({
        title: d.title || 'SOMU MOVIE BOX',
        artist: Number(w.se) > 0 ? `Season ${w.se} · Episode ${w.ep}` : 'Movie',
        artwork: artworkSrc ? [{ src: artworkSrc, sizes: '512x512', type: 'image/jpeg' }] : [],
      });
    } catch (_) {}
  }

  function buildWatchEpisodes(w) {
    if (!w || !Array.isArray(w.seasons) || !w.seasons.length) return '';
    const usable = w.seasons.filter((season) => Number(season.maxEp) > 0);
    if (!usable.length) return '';
    const currentSe = Number(w.se) || 0;
    const currentEp = Number(w.ep) || 0;
    const currentIndex = usable.findIndex((season) => Number(season.se) === currentSe);
    const season = currentIndex >= 0 ? usable[currentIndex] : usable[0];
    const seasonNo = Number(season.se);
    const maxEp = Number(season.maxEp) || 0;
    const onCurrentSeason = currentIndex >= 0;

    let prev = null;
    let next = null;
    if (onCurrentSeason) {
      if (currentEp > 1) {
        prev = { se: seasonNo, ep: currentEp - 1 };
      } else if (currentIndex > 0) {
        const prevSeason = usable[currentIndex - 1];
        prev = { se: Number(prevSeason.se), ep: Math.max(1, Number(prevSeason.maxEp) || 1) };
      }
      if (currentEp < maxEp) {
        next = { se: seasonNo, ep: Math.max(1, currentEp + 1) };
      } else if (currentIndex < usable.length - 1) {
        next = { se: Number(usable[currentIndex + 1].se), ep: 1 };
      }
    }

    const base = `#/watch/${esc(w.sid)}`;
    const dpSuffix = w.dp ? `&dp=${encodeURIComponent(w.dp)}` : '';
    const hrefFor = (se, ep) => `${base}?se=${se}&ep=${ep}${dpSuffix}`;
    const nav = [
      prev ? `<a class="btn btn-ghost btn-small" href="${hrefFor(prev.se, prev.ep)}">← Previous</a>` : '',
      next ? `<a class="btn btn-ghost btn-small" href="${hrefFor(next.se, next.ep)}">Next →</a>` : '',
    ].join('');
    const seasonChips = usable.map((item) => {
      const no = Number(item.se);
      const active = no === seasonNo;
      return `<a class="chip ${active ? 'active' : ''}" href="${hrefFor(no, 1)}" ${active ? 'aria-current="true"' : ''}>Season ${esc(no)}</a>`;
    }).join('');
    let episodeButtons = '';
    for (let e = 1; e <= maxEp; e += 1) {
      const active = onCurrentSeason && e === currentEp;
      episodeButtons += `<a class="episode-btn ${active ? 'active' : ''}" href="${hrefFor(seasonNo, e)}" aria-label="Season ${seasonNo} episode ${e}" ${active ? 'aria-current="true"' : ''}>${e}</a>`;
    }
    return `
      <section class="watch-episodes">
        <div class="watch-episodes-head">
          <h2>Episodes · Season ${esc(seasonNo)}</h2>
          <div class="ep-nav">${nav}</div>
        </div>
        <div class="season-chips">${seasonChips}</div>
        <div class="ep-strip">${episodeButtons}</div>
      </section>`;
  }

  function renderWatchData() {
    const w = state.watch;
    if (!w) return;
    const d = w.detail || {};
    const title = d.title || (w.data && w.data.title) || 'Watch';
    const cover = imgUrl(d.cover);
    const isSeries = Number(d.subjectType) === 2 || Number(d.seNum) > 0
      || (Array.isArray(w.seasons) && w.seasons.length > 0) || Number(w.se) > 0;
    let episodeLabel = 'Movie';
    if (isSeries) episodeLabel = Number(w.se) > 0 ? `Season ${w.se} · Episode ${w.ep}` : 'TV Series';
    const subBits = [episodeLabel, yearOf(d.releaseDate), d.corner || ''].filter(Boolean);
    const subHtml = subBits.map((bit, index) => (index ? '<span class="dot">•</span>' : '') + '<span>' + esc(bit) + '</span>').join('');

    const hasStreams = w.streams.length > 0;
    let emptyReason = 'No MP4 stream was returned for this episode.';
    if (w.data && w.data.vipLocked) emptyReason = 'This episode is locked for VIP members on a visitor token.';
    else if (d.hasResource === false) emptyReason = 'No stream has been uploaded for this episode yet.';
    else if (w.data && Array.isArray(w.data.dash) && w.data.dash.length) emptyReason = 'Only a DASH source is available for this episode. This web client plays MP4 streams, so try another episode.';

    const posterAttr = cover ? ` poster="${esc(cover)}"` : '';
    const playerHtml = hasStreams
      ? `<div class="player-wrap" id="player-wrap">
          <video id="player" playsinline webkit-playsinline preload="metadata" referrerpolicy="no-referrer"${posterAttr} aria-label="${esc(title)}"></video>
          <div class="player-buffering" aria-hidden="true"><span class="spinner"></span></div>
          <div class="player-ui" id="player-ui">
            <div class="player-top">
              <span class="player-badge" id="player-badge"><span class="live-dot"></span><span id="player-badge-text">Premium</span></span>
              <div class="player-top-actions">
                <button class="pbtn" type="button" data-player="fit" aria-label="Fill screen" aria-pressed="false" title="Fill / fit screen">${P_ICON.fit}</button>
                <button class="pbtn" type="button" data-player="pip" aria-label="Picture in picture" title="Picture in picture">${P_ICON.pip}</button>
                <button class="pbtn" type="button" data-player="fullscreen" aria-label="Full screen" title="Full screen"><span class="ic-enter">${P_ICON.full}</span><span class="ic-exit">${P_ICON.exitFull}</span></button>
              </div>
            </div>
            <button class="player-bigplay" id="player-bigplay" type="button" data-player="toggle" aria-label="Play">${P_ICON.play}</button>
            <div class="player-bottom">
              <input class="player-seek" id="player-seek" type="range" min="0" max="1000" step="1" value="0" aria-label="Seek">
              <div class="player-ctrl-row">
                <button class="pbtn small" id="player-toggle" type="button" data-player="toggle" aria-label="Play" title="Play / Pause"><span class="ic-play">${P_ICON.play}</span><span class="ic-pause">${P_ICON.pause}</span></button>
                <button class="pbtn small player-skip" type="button" data-player="back10" aria-label="Back 10 seconds" title="Back 10 seconds">${P_ICON.back10}</button>
                <button class="pbtn small player-skip" type="button" data-player="fwd10" aria-label="Forward 10 seconds" title="Forward 10 seconds">${P_ICON.fwd10}</button>
                <span class="player-time"><span id="player-current">0:00</span><span class="player-time-sep">/</span><span id="player-duration">0:00</span></span>
                <span class="player-spacer"></span>
                <span class="player-vol-wrap">
                  <button class="pbtn small" id="player-mute" type="button" data-player="mute" aria-label="Mute" title="Mute"><span class="ic-vol">${P_ICON.volume}</span><span class="ic-muted">${P_ICON.mute}</span></button>
                  <input class="player-volume" id="player-volume" type="range" min="0" max="1" step="0.05" value="1" aria-label="Volume">
                </span>
                <button class="pbtn small pbtn-cc" id="player-cc" type="button" data-player="captions" aria-label="Toggle subtitles" aria-pressed="true" title="Subtitles">CC</button>
                <button class="pbtn small pbtn-text" id="player-speed" type="button" data-player="speed" aria-label="Playback speed" title="Playback speed">1×</button>
                <button class="pbtn small" type="button" data-player="fullscreen" aria-label="Full screen" title="Full screen"><span class="ic-enter">${P_ICON.full}</span><span class="ic-exit">${P_ICON.exitFull}</span></button>
              </div>
            </div>
          </div>
          <div class="player-overlay" id="player-overlay" hidden></div>
        </div>`
      : `<div class="watch-empty"><div class="state-icon">${ICON_PLAY}</div><h3>No stream available</h3><p>${esc(emptyReason)}</p></div>`;

    const qualityButtons = w.streams.map((stream, index) => {
      const label = stream.resolution ? `${stream.resolution}p` : 'Auto';
      return `<button class="quality-btn ${index === w.index ? 'active' : ''}" type="button" data-quality="${index}">${esc(label)}${stream.codecName ? `<span>${esc(stream.codecName)}</span>` : ''}</button>`;
    }).join('');
    const audioHtml = audioChipsHtml(d, w.sid, '#/watch',
      '?se=' + encodeURIComponent(w.se) + '&ep=' + encodeURIComponent(w.ep));
    const controlsHtml = `
      <div class="watch-controls">
        ${audioHtml}
        ${hasStreams
          ? `<div class="quality-row"><span class="control-label">Quality</span><div class="quality-chips" id="quality-chips">${qualityButtons}</div></div><div class="source-info" id="source-info">${streamInfoHtml(w)}</div>`
          : '<div class="source-info"><span>No MP4 source</span></div>'}
        <button class="btn btn-ghost btn-small" type="button" id="refresh-play">↻ Refresh stream</button>
      </div>`;

    view.innerHTML = `
      <div class="page watch-page">
        <div class="watch-top">
          <a class="back-link" href="#/detail/${esc(w.sid)}">← Back to details</a>
          <h1 class="watch-title">${esc(title)}</h1>
          <div class="watch-sub">${subHtml}</div>
        </div>
        ${playerHtml}
        ${controlsHtml}
        <p class="note">Playback links are short-lived. If the video stalls or fails, tap “Refresh stream” to get fresh sources.</p>
        ${buildWatchEpisodes(w)}
      </div>`;

    const refreshButton = document.getElementById('refresh-play');
    if (refreshButton) refreshButton.addEventListener('click', refreshWatchSources);
    if (hasStreams) setupWatchPlayer();
    setupReveal();
  }

  async function refreshWatchSources(options = {}) {
    const w = state.watch;
    if (!w) return;
    const silent = Boolean(options && options.silent);
    const video = document.getElementById('player');
    const resumeAt = video ? (video.currentTime || 0) : 0;
    const wasPlaying = video ? (!video.paused && !video.ended) : false;
    const previousResolution = w.streams[w.index] ? w.streams[w.index].resolution : null;
    const seq = ++state.watchSeq;
    const refreshButton = document.getElementById('refresh-play');
    if (refreshButton) {
      refreshButton.disabled = true;
      refreshButton.textContent = 'Refreshing…';
    }
    if (document.getElementById('player-overlay')) {
      setPlayerOverlay('Refreshing stream…', 'Fetching a fresh playback link.', { spinner: true });
    }
    try {
      const params = { subjectId: w.sid, se: w.se, ep: w.ep };
      if (w.dp) params.detailPath = w.dp;
      const json = await api('/api/play', params);
      if (seq !== state.watchSeq || !isRoute('watch')) return;
      const data = json.data || {};
      const streams = normalizeStreams(data.streams);
      let index = 0;
      if (previousResolution != null) {
        const found = streams.findIndex((stream) => stream.resolution === previousResolution);
        if (found >= 0) index = found;
      }
      state.watch = {
        ...w,
        dp: json.detailPath || w.dp,
        referer: json.referer || w.referer,
        play: json,
        data,
        streams,
        index,
        resumeAt,
        resumePlay: wasPlaying,
        captionSeq: 0,
        errorShown: false,
      };
      renderWatchData();
      if (!silent) toast('Playback link refreshed');
    } catch (err) {
      if (seq !== state.watchSeq || !isRoute('watch')) return;
      if (refreshButton) {
        refreshButton.disabled = false;
        refreshButton.textContent = '↻ Refresh stream';
      }
      if (document.getElementById('player-overlay')) {
        setPlayerOverlay('Could not refresh the stream', err.message || 'Please try again.', { refresh: true });
      }
      toast('Could not refresh stream');
    }
  }

  function setupWatchPlayer() {
    const video = document.getElementById('player');
    if (!video) return;
    if (state.playerCleanup) {
      try { state.playerCleanup(); } catch (_) {}
      state.playerCleanup = null;
    }
    const wrap = document.getElementById('player-wrap');
    try { video.referrerPolicy = 'no-referrer'; } catch (_) {}
    const seekEl = document.getElementById('player-seek');
    const currentEl = document.getElementById('player-current');
    const durationEl = document.getElementById('player-duration');
    const badgeTextEl = document.getElementById('player-badge-text');
    const toggleBtn = document.getElementById('player-toggle');
    const bigPlayBtn = document.getElementById('player-bigplay');
    const muteBtn = document.getElementById('player-mute');
    const volumeEl = document.getElementById('player-volume');
    const ccBtn = document.getElementById('player-cc');
    const speedBtn = document.getElementById('player-speed');
    const pipBtn = wrap ? wrap.querySelector('[data-player="pip"]') : null;
    const SPEEDS = [1, 1.25, 1.5, 2, 0.75];
    let pendingResume = null;
    let idleTimer = 0;
    let seeking = false;
    let speedIndex = 0;
    let lastVolume = 1;
    let shortsFsTried = false;
    let pseudoFullscreen = false;
    let lastFsActive = false;
    let relayStallTimer = 0;

    if (pipBtn && !(document.pictureInPictureEnabled && typeof video.requestPictureInPicture === 'function')) {
      pipBtn.hidden = true;
    }

    function removePendingResume() {
      if (pendingResume) {
        video.removeEventListener('loadedmetadata', pendingResume);
        pendingResume = null;
      }
    }

    function proxyUrl(stream, w) {
      return streamProxyUrl(stream.url, w.referer);
    }

    // Vercel Hobby functions can serve one response for at most 300 seconds.
    // If the relay stream is cut or stalls, silently fetch a fresh play URL and
    // resume at the current position instead of stopping the movie.
    function autoHealRelay() {
      const w = state.watch;
      if (!w || !video.isConnected || !RELAY_ORIGIN) return false;
      const src = video.getAttribute('src') || '';
      if (src.indexOf(RELAY_ORIGIN + '/api/stream?') !== 0) return false;
      const now = Date.now();
      if (w.autoHealAt && now - w.autoHealAt < 15000) return true;
      w.autoHealCount = (w.autoHealCount || 0) + 1;
      w.autoHealAt = now;
      if (w.autoHealCount > 60) return false;
      try { video.pause(); } catch (_) {}
      refreshWatchSources({ silent: true });
      return true;
    }

    // ---------------------------------------------------------- fullscreen / orientation
    function fullscreenElement() {
      return document.fullscreenElement || document.webkitFullscreenElement || null;
    }

    function isNativeFullscreen() {
      return !!wrap && fullscreenElement() === wrap;
    }

    function isPlayerFullscreen() {
      return !!wrap && (pseudoFullscreen || isNativeFullscreen());
    }

    function tgWebApp() {
      try { return (window.Telegram && window.Telegram.WebApp) || null; } catch (_) { return null; }
    }

    function onBackButton() {
      if (isPlayerFullscreen()) exitFullscreen();
    }

    // Telegram Mini Apps on Android often reject/ignore the HTML Fullscreen API.
    // CSS `.is-fullscreen` is the guaranteed full-viewport fallback; when the
    // Telegram SDK supports it we also expand the whole Mini App to fullscreen.
    function setTelegramFullscreen(active) {
      const tgApp = tgWebApp();
      if (!tgApp) return;
      try {
        if (active) {
          if (typeof tgApp.requestFullscreen === 'function' && !tgApp.isFullscreen) {
            const r = tgApp.requestFullscreen();
            if (r && typeof r.catch === 'function') r.catch(() => {});
          }
          if (typeof tgApp.disableVerticalSwipes === 'function') tgApp.disableVerticalSwipes();
          if (tgApp.BackButton) {
            if (typeof tgApp.BackButton.show === 'function') tgApp.BackButton.show();
            if (typeof tgApp.BackButton.onClick === 'function') tgApp.BackButton.onClick(onBackButton);
          }
        } else {
          if (tgApp.BackButton) {
            if (typeof tgApp.BackButton.offClick === 'function') tgApp.BackButton.offClick(onBackButton);
            if (typeof tgApp.BackButton.hide === 'function') tgApp.BackButton.hide();
          }
          if (typeof tgApp.enableVerticalSwipes === 'function') tgApp.enableVerticalSwipes();
          if (tgApp.isFullscreen && typeof tgApp.exitFullscreen === 'function') {
            const r = tgApp.exitFullscreen();
            if (r && typeof r.catch === 'function') r.catch(() => {});
          }
        }
      } catch (_) {}
    }

    function lockFullscreenClasses() {
      if (wrap) wrap.classList.add('is-fullscreen');
      document.documentElement.classList.add('player-fullscreen-open');
      document.body.classList.add('player-fullscreen-open');
    }

    function unlockFullscreenClasses() {
      pseudoFullscreen = false;
      if (wrap) wrap.classList.remove('is-fullscreen');
      document.documentElement.classList.remove('player-fullscreen-open');
      document.body.classList.remove('player-fullscreen-open');
    }

    function requestFullscreen() {
      if (!wrap) return;
      // Apply the CSS full-viewport mode immediately, then layer native
      // fullscreen / Telegram fullscreen on top when the host allows it.
      pseudoFullscreen = true;
      lockFullscreenClasses();
      syncFullscreenUi();
      const fn = wrap.requestFullscreen || wrap.webkitRequestFullscreen;
      if (fn && !isNativeFullscreen()) {
        try {
          const result = fn.call(wrap);
          if (result && typeof result.catch === 'function') result.catch(() => {});
        } catch (_) {}
      } else if (!fn && !isNativeFullscreen() && typeof video.webkitEnterFullscreen === 'function') {
        try { video.webkitEnterFullscreen(); } catch (_) {}
      }
      showUi();
      scheduleIdle();
    }

    function exitFullscreen() {
      const wasNative = isNativeFullscreen();
      const exit = document.exitFullscreen || document.webkitExitFullscreen;
      // Clear the fallback classes before calling the native API so its
      // synchronous fullscreenchange handler does not re-enter exitFullscreen.
      unlockFullscreenClasses();
      if (wasNative && exit) {
        try {
          const result = exit.call(document);
          if (result && typeof result.catch === 'function') result.catch(() => {});
        } catch (_) {}
      }
      syncFullscreenUi();
      showUi();
      scheduleIdle();
    }

    function toggleFullscreen() {
      if (isPlayerFullscreen()) exitFullscreen();
      else requestFullscreen();
    }

    function syncFullscreenUi() {
      if (!wrap) return;
      const active = isPlayerFullscreen();
      wrap.classList.toggle('is-fullscreen', active);
      if (active !== lastFsActive) {
        lastFsActive = active;
        setTelegramFullscreen(active);
      }
      wrap.querySelectorAll('[data-player="fullscreen"]').forEach((button) => {
        button.setAttribute('aria-label', active ? 'Exit full screen' : 'Full screen');
        button.setAttribute('title', active ? 'Exit full screen' : 'Full screen');
      });
      if (active && wrap.classList.contains('is-portrait') && screen.orientation && typeof screen.orientation.lock === 'function') {
        try {
          const lock = screen.orientation.lock('portrait');
          if (lock && typeof lock.catch === 'function') lock.catch(() => {});
        } catch (_) {}
      }
    }

    // ---------------------------------------------------------- badge / aspect ratio (shorts)
    function updateBadge() {
      if (!badgeTextEl) return;
      const w = state.watch;
      const stream = w && w.streams[w.index];
      const bits = [];
      if (wrap && wrap.classList.contains('is-portrait')) bits.push('Shorts');
      if (stream && stream.resolution) bits.push(stream.resolution + 'p');
      bits.push(stream && stream.codecName ? String(stream.codecName).toUpperCase() : 'Auto');
      badgeTextEl.textContent = bits.join(' · ');
    }

    function detectAspect() {
      if (!wrap) return;
      const vw = Number(video.videoWidth) || 0;
      const vh = Number(video.videoHeight) || 0;
      if (!vw || !vh) return;
      const portrait = vh > vw;
      wrap.classList.toggle('is-portrait', portrait);
      if (portrait) wrap.style.aspectRatio = vw + ' / ' + vh;
      else wrap.style.aspectRatio = '';
      updateBadge();
      syncFullscreenUi();
    }

    // ---------------------------------------------------------- timeline / time
    function paintSeek() {
      if (!seekEl) return;
      const dur = Number(video.duration);
      const safeDur = Number.isFinite(dur) && dur > 0 ? dur : 0;
      let played = 0;
      if (seeking) played = Math.min(100, Math.max(0, (Number(seekEl.value) || 0) / 10));
      else if (safeDur > 0) played = Math.min(100, Math.max(0, (video.currentTime / safeDur) * 100));
      seekEl.style.setProperty('--played', played.toFixed(2) + '%');
      let buffered = played;
      try {
        if (safeDur > 0 && video.buffered && video.buffered.length) {
          buffered = Math.max(played, Math.min(100, (video.buffered.end(video.buffered.length - 1) / safeDur) * 100));
        }
      } catch (_) {}
      seekEl.style.setProperty('--buffered', buffered.toFixed(2) + '%');
    }

    function syncTime() {
      const dur = Number(video.duration);
      const safeDur = Number.isFinite(dur) && dur > 0 ? dur : 0;
      const cur = seeking && seekEl ? ((Number(seekEl.value) || 0) / 1000) * safeDur : (video.currentTime || 0);
      if (currentEl) currentEl.textContent = fmtClock(cur);
      if (durationEl) durationEl.textContent = safeDur > 0 ? fmtClock(safeDur) : '0:00';
      if (seekEl && !seeking && safeDur > 0) seekEl.value = String(Math.round((cur / safeDur) * 1000));
      paintSeek();
    }

    // ---------------------------------------------------------- controls visibility
    function showUi() {
      if (wrap) wrap.classList.remove('is-idle');
    }

    function scheduleIdle() {
      clearTimeout(idleTimer);
      if (!wrap) return;
      if (video.paused || video.ended) return;
      idleTimer = setTimeout(() => {
        if (!wrap.isConnected || video.paused || video.ended || seeking) return;
        wrap.classList.add('is-idle');
      }, 3200);
    }

    // ---------------------------------------------------------- playback actions
    function togglePlay() {
      if (video.paused || video.ended) {
        // Shorts / portrait videos open in full screen on the first tap.
        if (wrap && wrap.classList.contains('is-portrait') && !isPlayerFullscreen() && !shortsFsTried) {
          shortsFsTried = true;
          requestFullscreen();
        }
        const attempt = video.play();
        if (attempt && typeof attempt.catch === 'function') attempt.catch(() => {});
      } else {
        video.pause();
      }
    }

    function skip(delta) {
      const dur = Number(video.duration);
      let next = (video.currentTime || 0) + delta;
      if (Number.isFinite(dur) && dur > 0) next = Math.min(Math.max(0, next), Math.max(0, dur - 0.1));
      else next = Math.max(0, next);
      try { video.currentTime = next; } catch (_) {}
      syncTime();
      showUi();
      scheduleIdle();
    }

    function syncVolumeUi() {
      const muted = !!(video.muted || video.volume === 0);
      if (muteBtn) {
        muteBtn.classList.toggle('is-muted', muted);
        muteBtn.setAttribute('aria-label', muted ? 'Unmute' : 'Mute');
        muteBtn.setAttribute('title', muted ? 'Unmute' : 'Mute');
      }
      if (volumeEl) {
        const shown = muted ? 0 : (Number.isFinite(video.volume) ? video.volume : 1);
        if (document.activeElement !== volumeEl) volumeEl.value = String(shown);
        volumeEl.style.setProperty('--vol', Math.round(shown * 100) + '%');
      }
    }

    function setVolume(next) {
      const value = Math.min(1, Math.max(0, Number(next) || 0));
      video.muted = value === 0;
      if (value > 0) video.volume = value;
      syncVolumeUi();
    }

    function toggleMute() {
      if (video.muted || video.volume === 0) {
        video.muted = false;
        if (video.volume === 0) video.volume = lastVolume || 1;
      } else {
        video.muted = true;
      }
      syncVolumeUi();
    }

    function captionTracks() {
      try { return Array.from(video.textTracks || []); } catch (_) { return []; }
    }

    function toggleCaptions() {
      const tracks = captionTracks().filter((track) => !track.kind || track.kind === 'subtitles' || track.kind === 'captions');
      if (!tracks.length) {
        toast('No subtitles available for this stream');
        return;
      }
      const nextOn = !tracks.some((track) => track.mode === 'showing');
      tracks.forEach((track, index) => {
        try { track.mode = nextOn && index === 0 ? 'showing' : 'disabled'; } catch (_) {}
      });
      syncCaptionsUi();
      toast(nextOn ? 'Subtitles on' : 'Subtitles off');
    }

    function syncCaptionsUi() {
      if (!ccBtn) return;
      const tracks = captionTracks().filter((track) => !track.kind || track.kind === 'subtitles' || track.kind === 'captions');
      if (!tracks.length) {
        ccBtn.classList.remove('is-on');
        ccBtn.classList.add('is-off');
        ccBtn.setAttribute('aria-pressed', 'false');
        return;
      }
      ccBtn.classList.remove('is-off');
      const on = tracks.some((track) => track.mode === 'showing');
      ccBtn.classList.toggle('is-on', on);
      ccBtn.setAttribute('aria-pressed', on ? 'true' : 'false');
    }

    function applySpeed() {
      const rate = SPEEDS[speedIndex] || 1;
      try { video.playbackRate = rate; } catch (_) {}
      if (speedBtn) speedBtn.textContent = String(rate) + '×';
    }

    function toggleFit(force) {
      if (!wrap) return;
      const next = typeof force === 'boolean' ? force : !wrap.classList.contains('is-fill');
      wrap.classList.toggle('is-fill', next);
      wrap.querySelectorAll('[data-player="fit"]').forEach((button) => {
        button.setAttribute('aria-pressed', next ? 'true' : 'false');
        button.classList.toggle('is-on', next);
      });
    }

    async function togglePip() {
      if (!(document.pictureInPictureEnabled && typeof video.requestPictureInPicture === 'function')) {
        toast('Picture-in-picture is not supported here');
        return;
      }
      try {
        if (document.pictureInPictureElement === video) {
          if (document.exitPictureInPicture) await document.exitPictureInPicture();
        } else {
          await video.requestPictureInPicture();
        }
      } catch (_) {
        toast('Picture-in-picture is not available right now');
      }
    }

    // ---------------------------------------------------------- captions / stream loading
    async function loadCaptionsFor(stream, w) {
      if (!stream || !stream.id) return;
      const seq = ++w.captionSeq;
      video.querySelectorAll('track').forEach((track) => track.remove());
      try { syncCaptionsUi(); } catch (_) {}
      try {
        const json = await api('/api/captions', { subjectId: w.sid, resourceId: stream.id, episode: 0 });
        if (!video.isConnected || state.watch !== w || w.streams[w.index] !== stream || seq !== w.captionSeq) return;
        const captions = json.data && Array.isArray(json.data.captions) ? json.data.captions : [];
        captions.forEach((caption, index) => {
          const track = document.createElement('track');
          track.kind = 'subtitles';
          track.label = caption.lanName || caption.lan || 'Subtitle';
          track.srclang = caption.lan || 'und';
          track.src = caption.url || '';
          if (index === 0) track.default = true;
          video.appendChild(track);
          if (index === 0 && track.track) {
            try { track.track.mode = 'showing'; } catch (_) {}
          }
        });
        try { syncCaptionsUi(); } catch (_) {}
        setTimeout(() => { if (video.isConnected) { try { syncCaptionsUi(); } catch (_) {} } }, 350);
      } catch (_) {
        // Subtitles are optional.
      }
    }

    function loadQuality(index, options = {}) {
      const w = state.watch;
      if (!w || !w.streams[index]) return;
      const stream = w.streams[index];
      const startAt = options.resumeAt != null ? options.resumeAt : (w.resumeAt > 0.15 ? w.resumeAt : (video.currentTime || 0));
      const shouldPlay = options.play != null ? options.play : (w.resumePlay || (!video.paused && !video.ended));
      w.resumeAt = 0;
      w.resumePlay = false;
      w.index = index;
      w.errorShown = false;
      hidePlayerOverlay();
      if (wrap) wrap.classList.remove('is-buffering', 'is-idle', 'is-playing');

      const qualityChips = document.getElementById('quality-chips');
      if (qualityChips) {
        qualityChips.querySelectorAll('.quality-btn').forEach((button) => {
          button.classList.toggle('active', Number(button.dataset.quality) === index);
        });
      }
      const sourceInfo = document.getElementById('source-info');
      if (sourceInfo) sourceInfo.innerHTML = streamInfoHtml(w);
      updateBadge();

      removePendingResume();
      const pendingSeek = startAt > 0.15 ? startAt : 0;
      pendingResume = () => {
        pendingResume = null;
        if (pendingSeek > 0.15) {
          try {
            const duration = Number(video.duration);
            video.currentTime = Number.isFinite(duration) && duration > 0 && pendingSeek < duration ? pendingSeek : 0;
          } catch (_) {}
        }
        if (shouldPlay) {
          const attempt = video.play();
          if (attempt && typeof attempt.catch === 'function') attempt.catch(() => {});
        }
      };
      video.addEventListener('loadedmetadata', pendingResume, { once: true });
      video.src = proxyUrl(stream, w);
      video.load();
      loadCaptionsFor(stream, w);
      updateMediaSession(w, stream);
    }

    // ---------------------------------------------------------- UI events
    if (wrap) {
      wrap.addEventListener('click', (event) => {
        const target = event.target instanceof Element ? event.target : null;
        if (!target) return;
        const button = target.closest('[data-player]');
        if (button) {
          event.preventDefault();
          event.stopPropagation();
          const action = button.dataset.player;
          if (action === 'toggle') togglePlay();
          else if (action === 'back10') skip(-10);
          else if (action === 'fwd10') skip(10);
          else if (action === 'mute') toggleMute();
          else if (action === 'captions') toggleCaptions();
          else if (action === 'speed') {
            speedIndex = (speedIndex + 1) % SPEEDS.length;
            applySpeed();
            toast('Playback speed ' + (speedBtn ? speedBtn.textContent : ''));
          } else if (action === 'fit') toggleFit();
          else if (action === 'pip') togglePip();
          else if (action === 'fullscreen') toggleFullscreen();
          showUi();
          scheduleIdle();
          return;
        }
        if (target === video || target === wrap) {
          togglePlay();
          showUi();
          scheduleIdle();
        }
      });
      const wake = () => { showUi(); scheduleIdle(); };
      wrap.addEventListener('pointermove', wake);
      wrap.addEventListener('pointerdown', wake);
      wrap.addEventListener('dblclick', (event) => {
        if (event.target instanceof Element && event.target.closest('.player-top, .player-bottom')) return;
        event.preventDefault();
        toggleFullscreen();
        showUi();
        scheduleIdle();
      });
    }

    if (seekEl) {
      seekEl.addEventListener('input', () => {
        seeking = true;
        const dur = Number(video.duration);
        const safeDur = Number.isFinite(dur) && dur > 0 ? dur : 0;
        if (safeDur > 0) {
          try { video.currentTime = ((Number(seekEl.value) || 0) / 1000) * safeDur; } catch (_) {}
        }
        syncTime();
        showUi();
      });
      const endSeek = () => {
        if (!seeking) return;
        seeking = false;
        syncTime();
        scheduleIdle();
      };
      seekEl.addEventListener('change', endSeek);
      seekEl.addEventListener('pointerup', endSeek);
      seekEl.addEventListener('pointercancel', endSeek);
      seekEl.addEventListener('pointerdown', () => { seeking = true; showUi(); });
    }

    if (volumeEl) {
      const onVolume = () => setVolume(Number(volumeEl.value) || 0);
      volumeEl.addEventListener('input', onVolume);
      volumeEl.addEventListener('change', onVolume);
    }

    video.addEventListener('loadedmetadata', () => {
      detectAspect();
      syncTime();
      syncCaptionsUi();
    });
    video.addEventListener('durationchange', syncTime);
    video.addEventListener('timeupdate', syncTime);
    video.addEventListener('progress', paintSeek);
    video.addEventListener('seeked', () => {
      if (wrap) wrap.classList.remove('is-buffering');
      syncTime();
    });
    video.addEventListener('play', () => {
      if (wrap) { wrap.classList.add('is-playing'); wrap.classList.remove('is-idle'); }
      if (toggleBtn) toggleBtn.setAttribute('aria-label', 'Pause');
      if (bigPlayBtn) bigPlayBtn.setAttribute('aria-label', 'Pause');
      scheduleIdle();
    });
    video.addEventListener('pause', () => {
      clearTimeout(idleTimer);
      if (wrap) { wrap.classList.remove('is-playing', 'is-idle'); }
      if (toggleBtn) toggleBtn.setAttribute('aria-label', 'Play');
      if (bigPlayBtn) bigPlayBtn.setAttribute('aria-label', video.ended ? 'Replay' : 'Play');
    });
    video.addEventListener('waiting', () => {
      if (wrap) wrap.classList.add('is-buffering');
      clearTimeout(relayStallTimer);
      relayStallTimer = setTimeout(() => {
        if (!video.isConnected || video.paused || video.ended || video.readyState >= 3) return;
        autoHealRelay();
      }, 15000);
    });
    video.addEventListener('canplay', () => {
      clearTimeout(relayStallTimer);
      if (wrap) wrap.classList.remove('is-buffering');
    });
    video.addEventListener('seeking', () => { if (wrap) wrap.classList.add('is-buffering'); });
    video.addEventListener('ended', () => {
      clearTimeout(idleTimer);
      clearTimeout(relayStallTimer);
      if (wrap) wrap.classList.remove('is-playing', 'is-buffering', 'is-idle');
    });
    video.addEventListener('volumechange', () => {
      if (!video.muted && video.volume > 0) lastVolume = video.volume;
      syncVolumeUi();
    });

    function onKeyDown(event) {
      if (!video.isConnected) {
        document.removeEventListener('keydown', onKeyDown);
        return;
      }
      const target = event.target instanceof Element ? event.target : null;
      if (target && target.closest('input, textarea, select, button, a, [contenteditable="true"]')) return;
      if (event.metaKey || event.ctrlKey || event.altKey) return;
      if (!state.currentRoute || state.currentRoute.name !== 'watch') return;
      const key = event.key;
      if (key === 'Escape') {
        if (isPlayerFullscreen()) {
          event.preventDefault();
          exitFullscreen();
        }
        return;
      }
      if (key === ' ' || key === 'k' || key === 'K') {
        event.preventDefault();
        togglePlay();
      } else if (key === 'ArrowLeft') {
        event.preventDefault();
        skip(-10);
      } else if (key === 'ArrowRight') {
        event.preventDefault();
        skip(10);
      } else if (key === 'ArrowUp') {
        event.preventDefault();
        setVolume((video.muted ? 0 : video.volume) + 0.1);
      } else if (key === 'ArrowDown') {
        event.preventDefault();
        setVolume((video.muted ? 0 : video.volume) - 0.1);
      } else if (key === 'm' || key === 'M') {
        toggleMute();
      } else if (key === 'f' || key === 'F') {
        toggleFullscreen();
      } else if (key === 'c' || key === 'C') {
        toggleCaptions();
      } else {
        return;
      }
      showUi();
      scheduleIdle();
    }
    document.addEventListener('keydown', onKeyDown);

    function onFullscreenChange() {
      if (!video.isConnected) {
        document.removeEventListener('fullscreenchange', onFullscreenChange);
        document.removeEventListener('webkitfullscreenchange', onFullscreenChange);
        return;
      }
      // Native fullscreen exited (e.g. Android back gesture) while CSS fallback
      // was active: exit the whole player fullscreen state too.
      if (!fullscreenElement() && pseudoFullscreen) {
        exitFullscreen();
        return;
      }
      syncFullscreenUi();
      showUi();
      scheduleIdle();
    }
    document.addEventListener('fullscreenchange', onFullscreenChange);
    document.addEventListener('webkitfullscreenchange', onFullscreenChange);

    state.playerCleanup = () => {
      clearTimeout(idleTimer);
      clearTimeout(relayStallTimer);
      document.removeEventListener('keydown', onKeyDown);
      document.removeEventListener('fullscreenchange', onFullscreenChange);
      document.removeEventListener('webkitfullscreenchange', onFullscreenChange);
      unlockFullscreenClasses();
      if (lastFsActive) {
        lastFsActive = false;
        setTelegramFullscreen(false);
      }
    };

    syncTime();
    syncVolumeUi();
    applySpeed();
    syncCaptionsUi();
    updateBadge();

    video.addEventListener('error', () => {
      if (!video.isConnected || !video.getAttribute('src')) return;
      if (autoHealRelay()) return;
      const w = state.watch;
      if (w) w.errorShown = true;
      if (wrap) wrap.classList.remove('is-buffering');
      setPlayerOverlay('Playback failed', 'The video link may have expired or the source is temporarily unavailable. Refresh to get a new link.', { refresh: true });
    });
    video.addEventListener('playing', () => {
      clearTimeout(relayStallTimer);
      hidePlayerOverlay();
      if (wrap) wrap.classList.remove('is-buffering');
    });
    video.addEventListener('loadeddata', () => {
      const w = state.watch;
      if (w && !w.errorShown) hidePlayerOverlay();
    });
    video.addEventListener('loadedmetadata', () => {
      const w = state.watch;
      if (!w || w.promoRefreshTried) return;
      const stream = w.streams[w.index];
      if (isUpgradeNoticeStream(stream, video)) {
        w.promoRefreshTried = true;
        refreshWatchSources();
      }
    });

    const qualityChips = document.getElementById('quality-chips');
    if (qualityChips) {
      qualityChips.addEventListener('click', (event) => {
        const button = event.target.closest('.quality-btn');
        if (!button) return;
        const nextIndex = Number(button.dataset.quality);
        const w = state.watch;
        if (!w || !Number.isInteger(nextIndex) || nextIndex === w.index) return;
        loadQuality(nextIndex);
      });
    }

    const w = state.watch;
    if (!w) return;
    if (w.resumeAt > 0.15 || w.resumePlay) loadQuality(w.index, { resumeAt: w.resumeAt, play: w.resumePlay });
    else loadQuality(w.index);
  }

  async function renderWatch(sid, se, ep, dp) {
    const seq = ++state.watchSeq;
    state.watch = null;
    watchSkeleton();
    setTitle('Loading stream… · SOMU MOVIE BOX');
    try {
      const params = { subjectId: sid, se, ep };
      if (dp) params.detailPath = dp;
      const [playJson, detailJson] = await Promise.all([
        api('/api/play', params),
        api('/api/detail', { id: sid }).catch(() => null),
      ]);
      if (seq !== state.watchSeq || !isRoute('watch')) return;
      const detail = detailJson && detailJson.data ? detailJson.data : null;
      if (detail) {
        const autoHindi = preferredDubSid(detail);
        if (autoHindi && autoHindi !== String(sid)) {
          location.replace('#/watch/' + encodeURIComponent(autoHindi)
            + '?se=' + encodeURIComponent(se) + '&ep=' + encodeURIComponent(ep));
          return;
        }
      }
      let resumeAt = 0;
      let resumePlay = false;
      try {
        const saved = JSON.parse(sessionStorage.getItem(AUDIO_RESUME_KEY) || 'null');
        sessionStorage.removeItem(AUDIO_RESUME_KEY);
        if (saved && Date.now() - Number(saved.at || 0) < 900000
            && Number(saved.se) === se && Number(saved.ep) === ep
            && saved.key === audioResumeKey(detail && detail.title)
            && Number(saved.t) > 1) {
          resumeAt = Number(saved.t);
          resumePlay = Boolean(saved.play);
        }
      } catch (_) {}
      let seasons = [];
      if (detail && isSeriesDetail(detail)) {
        try {
          const seasonJson = await api('/api/season', { id: sid });
          if (seasonJson.data && Array.isArray(seasonJson.data.seasons)) seasons = seasonJson.data.seasons;
        } catch (_) {
          seasons = [];
        }
        if (seq !== state.watchSeq || !isRoute('watch')) return;
      }
      const data = playJson.data || {};
      const streams = normalizeStreams(data.streams);
      state.watch = {
        sid,
        se,
        ep,
        dp: playJson.detailPath || dp || '',
        referer: playJson.referer || 'https://moviebox01.com/',
        detail,
        seasons,
        play: playJson,
        data,
        streams,
        index: 0,
        resumeAt,
        resumePlay,
        captionSeq: 0,
        errorShown: false,
      };
      setTitle((detail && detail.title ? detail.title : 'Watch') + ' · SOMU MOVIE BOX');
      renderWatchData();
    } catch (err) {
      if (seq === state.watchSeq && isRoute('watch')) {
        setTitle('Stream unavailable · SOMU MOVIE BOX');
        renderErrorState('Could not load the stream. ' + err.message, () => renderWatch(sid, se, ep, dp));
      }
    }
  }

  // ------------------------------------------------------------------ web bot
  let botLog = null;

  function botEnsureLog() {
    if (botLog === null) {
      botLog = [{
        who: 'bot',
        html: '👋 Hi! Kaunsi movie ya series dekhni hai?<br>Naam likho — jaise <b>Avatar</b> ya <b>Breaking Bad</b>.',
      }];
    }
    return botLog;
  }

  function botBubble(who, html) {
    return `<div class="bot-msg ${who}"><div class="bot-bubble">${html}</div></div>`;
  }

  function botAppend(who, html) {
    botEnsureLog().push({ who, html });
    const idx = botLog.length - 1;
    const chat = document.getElementById('bot-chat');
    if (chat) {
      chat.insertAdjacentHTML('beforeend', botBubble(who, html));
      chat.scrollTop = chat.scrollHeight;
    }
    return idx;
  }

  function botUpdate(idx, html) {
    if (!botLog || !botLog[idx]) return;
    botLog[idx].html = html;
    const chat = document.getElementById('bot-chat');
    if (!chat) return;
    const node = chat.querySelectorAll('.bot-msg')[idx];
    if (node) {
      const bubble = node.querySelector('.bot-bubble');
      if (bubble) bubble.innerHTML = html;
      chat.scrollTop = chat.scrollHeight;
    }
  }

  function renderBot() {
    botEnsureLog();
    view.innerHTML = `
      <div class="page bot-page">
        <div class="bot-head">
          <div class="bot-head-icon" aria-hidden="true">🤖</div>
          <div class="bot-head-copy">
            <h1 class="bot-title">SOMU BOT</h1>
            <p class="bot-sub">Search • Preview • Play — sab yahin</p>
          </div>
        </div>
        <div class="bot-chat" id="bot-chat" aria-live="polite">
          ${botLog.map((m) => botBubble(m.who, m.html)).join('')}
        </div>
        <form class="bot-form" id="bot-form" autocomplete="off">
          <input id="bot-input" class="bot-input" type="text" placeholder="Movie ya series ka naam likho…" aria-label="Message SOMU bot" autocapitalize="off" spellcheck="false">
          <button class="btn btn-primary bot-send" type="submit">Send</button>
        </form>
      </div>`;
    const chat = document.getElementById('bot-chat');
    const form = document.getElementById('bot-form');
    const input = document.getElementById('bot-input');
    if (chat) chat.scrollTop = chat.scrollHeight;
    if (form) {
      form.addEventListener('submit', (event) => {
        event.preventDefault();
        const text = input ? input.value.trim() : '';
        if (!text) return;
        input.value = '';
        botSearch(text);
      });
    }
    if (input) setTimeout(() => { try { input.focus({ preventScroll: true }); } catch (_) {} }, 60);
  }

  async function botSearch(raw) {
    const q = String(raw || '').slice(0, 120);
    botAppend('user', esc(q));
    const idx = botAppend('bot', '<span class="bot-typing">🔍 Searching…</span>');
    try {
      const json = await cachedSearch(q, 1, 6);
      const data = (json && json.data) || {};
      const items = (data.items || data.subjects || [])
        .map((it) => (it && it.subject ? it.subject : it))
        .filter((s) => s && (s.subjectId || s.id));
      if (!items.length) {
        botUpdate(idx, `😕 Kuch nahi mila "<b>${esc(q)}</b>" ke liye. Doosra naam try karo.`);
        return;
      }
      const cards = items.slice(0, 6).map((s) => {
        const id = s.subjectId || s.id;
        const title = s.title || 'Untitled';
        const year = yearOf(s.releaseDate);
        const isSer = Number(s.subjectType) === 2;
        const cover = imgUrl(s.cover);
        return `<button class="bot-result" type="button" data-bot-detail="${esc(id)}">
          <span class="bot-result-thumb"><img src="${esc(cover)}" alt="" loading="lazy"></span>
          <span class="bot-result-info">
            <span class="bot-result-title">${esc(title)}</span>
            <span class="bot-result-meta">${isSer ? '📺 TV Series' : '🎬 Movie'}${year ? ' · ' + esc(year) : ''}</span>
          </span>
          <span class="bot-result-chev">›</span>
        </button>`;
      }).join('');
      botUpdate(idx, `<div class="bot-results">${cards}</div>`);
    } catch (err) {
      botUpdate(idx, `❌ Search failed: ${esc(err.message)}`);
    }
  }

  // MovieBox replaced most trailers with a 23s "app update" notice clip.
  function genuineTrailerUrl(d) {
    const video = d && d.trailer && d.trailer.VideoAddress;
    let meta = video && typeof video === 'object' ? video : {};
    let url = meta.url;
    if (!url && Array.isArray(d && d.preVideoAddress) && d.preVideoAddress[0]) {
      meta = d.preVideoAddress[0];
      url = meta && meta.url;
    }
    if (!url) return '';
    const u = String(url);
    const size = Number(meta.size) || 0;
    const dur = Number(meta.duration) || 0;
    if (u.includes('80da52722ee7de7a4303290af6783424')) return '';
    if (size === 824720 && (dur <= 0 || dur <= 35)) return '';
    return url;
  }

  async function botDetail(id) {
    const idx = botAppend('bot', '<span class="bot-typing">⏳ Title load ho raha hai…</span>');
    try {
      const [detailJson, seasonJson] = await Promise.all([
        api('/api/detail', { id }),
        api('/api/season', { id }).catch(() => null),
      ]);
      const d = (detailJson && detailJson.data) || {};
      const seasons = (seasonJson && seasonJson.data && Array.isArray(seasonJson.data.seasons)) ? seasonJson.data.seasons : [];
      const usable = seasons.filter((s) => Number(s.maxEp) > 0);
      const isSeries = isSeriesDetail(d) || usable.length > 0;
      let se = 0;
      let ep = 0;
      if (isSeries && usable.length) {
        se = usable[0].se != null ? usable[0].se : 1;
        ep = 1;
      }
      const metaBits = [
        ratingOf(d) ? '⭐ ' + ratingOf(d) : '',
        yearOf(d.releaseDate),
        d.duration || '',
        d.contentRating || '',
      ].filter(Boolean);
      const desc = String(d.description || '').replace(/\s+/g, ' ').trim();
      const cover = imgUrl(d.cover);
      const trailer = genuineTrailerUrl(d);
      const card = `
        <div class="bot-card">
          <div class="bot-card-top">
            ${cover ? `<img class="bot-card-poster" src="${esc(cover)}" alt="" loading="lazy">` : ''}
            <div class="bot-card-info">
              <div class="bot-card-title">${esc(d.title || 'Untitled')}</div>
              ${metaBits.length ? `<div class="bot-card-meta">${esc(metaBits.join(' · '))}</div>` : ''}
              ${d.genre ? `<div class="bot-card-tags">${esc(d.genre)}</div>` : ''}
              <div class="bot-card-type">${isSeries ? '📺 TV Series' + (usable.length ? ' · ' + usable.length + ' seasons' : '') : '🎬 Movie'}</div>
            </div>
          </div>
          ${desc ? `<p class="bot-card-desc">${esc(desc.slice(0, 260))}${desc.length > 260 ? '…' : ''}</p>` : ''}
          <div class="bot-card-actions">
            <a class="btn btn-primary btn-small" href="#/watch/${esc(id)}?se=${se}&ep=${ep}">${ICON_PLAY} Play</a>
            <a class="btn btn-ghost btn-small" href="#/detail/${esc(id)}">ℹ️ Details</a>
            ${trailer ? `<button class="btn btn-ghost btn-small" type="button" data-bot-preview="${esc(id)}">🎬 Preview</button>` : ''}
          </div>
        </div>`;
      botUpdate(idx, card);
    } catch (err) {
      botUpdate(idx, `❌ Detail failed: ${esc(err.message)}`);
    }
  }

  async function botPreview(id) {
    const idx = botAppend('bot', '<span class="bot-typing">🎬 Preview load ho raha hai…</span>');
    try {
      const detailJson = await api('/api/detail', { id });
      const d = (detailJson && detailJson.data) || {};
      const url = genuineTrailerUrl(d);
      if (!url) {
        botUpdate(idx, 'Is title ka official preview available nahi hai.');
        return;
      }
      const src = streamProxyUrl(url, 'https://moviebox01.com/');
      botUpdate(idx, `<div class="bot-preview">
        <div class="bot-preview-title">🎬 ${esc(d.title || 'Preview')} — Preview</div>
        <video class="bot-video" controls playsinline preload="metadata" referrerpolicy="no-referrer" src="${esc(src)}"></video>
      </div>`);
    } catch (err) {
      botUpdate(idx, `❌ Preview failed: ${esc(err.message)}`);
    }
  }

  // ------------------------------------------------------------------ routing
  function parseHash() {
    const raw = location.hash.replace(/^#/, '') || '/home/1';
    const split = raw.split('?');
    const path = split[0] || '/home/1';
    const query = split.slice(1).join('?');
    const segments = path.split('/').filter(Boolean).map((part) => {
      try { return decodeURIComponent(part); } catch (_) { return part; }
    });
    let params;
    try { params = new URLSearchParams(query); } catch (_) { params = new URLSearchParams(); }
    return { segments, params };
  }

  function route() {
    state.watchSeq += 1;
    stopPlayer();
    stopHero();
    hideSuggestions();
    const { segments, params } = parseHash();
    const name = segments[0] || 'home';

    if (name === 'home') {
      let tabId = Number(segments[1] || 1);
      if (!Number.isFinite(tabId) || !Object.prototype.hasOwnProperty.call(TABS, String(tabId))) tabId = 1;
      state.currentRoute = { name: 'home', tabId };
      state.lastTabId = tabId;
      updateNavActive(tabId);
      setTitle(TABS[String(tabId)] + ' · SOMU MOVIE BOX');
      window.scrollTo({ top: 0, behavior: 'auto' });
      renderHome(tabId);
      return;
    }

    if (name === 'search') {
      const q = (params.get('q') || '').trim();
      state.currentRoute = { name: 'search', q };
      updateNavActive(null);
      if (q) {
        searchInput.value = q;
        searchClear.hidden = false;
      } else {
        searchInput.value = '';
        searchClear.hidden = true;
      }
      window.scrollTo({ top: 0, behavior: 'auto' });
      renderSearch(q);
      return;
    }

    if (name === 'detail') {
      const sid = validSid(segments[1]);
      if (!sid) {
        location.replace('#/home/1');
        return;
      }
      state.currentRoute = { name: 'detail', id: String(sid) };
      updateNavActive(null);
      window.scrollTo({ top: 0, behavior: 'auto' });
      renderDetail(String(sid));
      return;
    }

    if (name === 'watch') {
      const sid = validSid(segments[1]);
      if (!sid) {
        location.replace('#/home/1');
        return;
      }
      const se = Math.max(0, parseInt(params.get('se') || '0', 10) || 0);
      const ep = Math.max(0, parseInt(params.get('ep') || '0', 10) || 0);
      const dp = params.get('dp') || '';
      state.currentRoute = { name: 'watch', id: String(sid), se, ep };
      updateNavActive(null);
      window.scrollTo({ top: 0, behavior: 'auto' });
      renderWatch(String(sid), se, ep, /^[0-9A-Za-z]{1,32}$/.test(dp) ? dp : '');
      return;
    }

    if (name === 'bot') {
      state.currentRoute = { name: 'bot' };
      updateNavActive(null);
      document.querySelectorAll('.nav-link[data-bot="1"]').forEach((link) => link.classList.add('active'));
      window.scrollTo({ top: 0, behavior: 'auto' });
      setTitle('Bot · SOMU MOVIE BOX');
      renderBot();
      return;
    }

    location.replace('#/home/1');
  }

  // ------------------------------------------------------------------ global events
  view.addEventListener('click', (event) => {
    const target = event.target instanceof Element ? event.target : null;
    if (!target) return;

    const scrollButton = target.closest('.scroll-btn');
    if (scrollButton) {
      const wrap = scrollButton.closest('.row-scroller-wrap');
      const scroller = wrap ? wrap.querySelector('.scroller') : null;
      if (scroller) {
        const direction = Number(scrollButton.dataset.dir) || 1;
        scroller.scrollBy({ left: direction * Math.max(280, scroller.clientWidth * 0.8), behavior: 'smooth' });
      }
      return;
    }

    const rankingChip = target.closest('[data-action="ranking"]');
    if (rankingChip) {
      selectRanking(rankingChip.dataset.row, Number(rankingChip.dataset.group), rankingChip);
      return;
    }

    const searchTerm = target.closest('[data-search-term]');
    if (searchTerm) {
      submitSearch(searchTerm.dataset.searchTerm);
    }

    const botDetailBtn = target.closest('[data-bot-detail]');
    if (botDetailBtn) {
      botDetail(botDetailBtn.dataset.botDetail);
      return;
    }

    const botPreviewBtn = target.closest('[data-bot-preview]');
    if (botPreviewBtn) {
      botPreview(botPreviewBtn.dataset.botPreview);
      return;
    }
  });

  document.addEventListener('error', (event) => {
    const target = event.target;
    if (!(target instanceof HTMLImageElement)) return;
    const src = target.getAttribute('src') || '';
    // Posters load directly from the image CDN. If that fails, fall back to the
    // server's /api/image proxy once; if the proxy fails, retry it once, then
    // reveal the built-in gradient/letter fallback.
    if (src.indexOf('/api/image?') !== 0) {
      if (target.dataset.proxyFallback !== '1' && /^https?:\/\//i.test(src)) {
        target.dataset.proxyFallback = '1';
        target.classList.remove('img-failed');
        target.src = '/api/image?url=' + encodeURIComponent(src);
        return;
      }
    } else if (target.dataset.proxyRetried !== '1') {
      target.dataset.proxyRetried = '1';
      target.classList.remove('img-failed');
      const retry = src + (src.indexOf('?') === -1 ? '?' : '&') + '_r=1';
      setTimeout(() => { target.src = retry; }, 250);
      return;
    }
    target.classList.add('img-failed');
  }, true);

  function init() {
    try {
      const tgApp = window.Telegram && window.Telegram.WebApp;
      if (tgApp) {
        if (typeof tgApp.ready === 'function') tgApp.ready();
        if (typeof tgApp.expand === 'function') tgApp.expand();
      }
    } catch (_) {}
    window.addEventListener('hashchange', route);
    initHeaderMotion();
    if (!location.hash) history.replaceState(null, '', '#/home/1');
    route();
  }

  init();
})();
