// ==UserScript==
// @name         Viddor Universal Media Sniffer
// @namespace    https://github.com/Hao-Tec/Viddor
// @version      1.6.0
// @description  Automatically detects video streams (.m3u8, .mp4, .mkv) and subtitles (.vtt, .srt) across all streaming sites and nested iframes, sending them to Viddor with 1 click.
// @author       Viddor
// @match        *://*/*
// @exclude      http*://localhost:8080/*
// @exclude      http*://127.0.0.1:8080/*
// @updateURL    http://localhost:8080/viddor-sniffer.user.js
// @downloadURL  http://localhost:8080/viddor-sniffer.user.js
// @connect      localhost
// @connect      localhost:8080
// @connect      127.0.0.1
// @connect      127.0.0.1:8080
// @grant        GM_xmlhttpRequest
// @grant        GM_setClipboard
// @grant        GM_notification
// @run-at       document-start
// @allFrames    true
// ==/UserScript==

(function () {
  'use strict';

  const VIDDOR_HOST = 'http://localhost:8080';
  const isTop = window.self === window.top;

  function escapeHtml(str) {
    if (str === null || str === undefined) return '';
    return String(str)
      .replace(/&/g, '&amp;')
      .replace(/</g, '&lt;')
      .replace(/>/g, '&gt;')
      .replace(/"/g, '&quot;')
      .replace(/'/g, '&#39;');
  }

  function isValidSubtitleUrl(rawUrl) {
    if (!rawUrl || typeof rawUrl !== 'string') return false;
    try {
      const parsed = new URL(rawUrl.trim(), window.location.href);
      if (parsed.protocol !== 'http:' && parsed.protocol !== 'https:') return false;
      const p = parsed.pathname.toLowerCase();
      if (
        /\/(thumbs?|thumbnails?|sprites?|storyboards?|previews?)\//i.test(p) ||
        /(^|\/)(thumbs?|thumbnails?|sprites?|storyboards?|bif|seek|preview)(?:[-_.]\w*)?\.(vtt|srt)$/i.test(p)
      ) {
        return false;
      }
      return true;
    } catch (_) {
      return false;
    }
  }

  // Stream state: url -> { url, subUrl, title, referer, type, priority, detectedAt }
  const MAX_DETECTED_STREAMS = 25;
  let detectedStreams = new Map();
  let detectedSubtitles = new Map(); // subUrl -> { url, label, lang }
  let seenResourceUrls = new Set();

  function isHttpUrl(raw) {
    if (!raw || typeof raw !== 'string') return false;
    return /^https?:\/\//i.test(raw.trim());
  }

  function recordStream(item) {
    if (!item || !isHttpUrl(item.url)) return false;
    const isNew = !detectedStreams.has(item.url);
    const existing = detectedStreams.get(item.url);
    if (existing) {
      // Preserve original detectedAt for stable recency ordering; only fill missing subtitle/title
      item.detectedAt = existing.detectedAt || Date.now();
      if (!item.subUrl && existing.subUrl) item.subUrl = existing.subUrl;
      if (!isNew && existing.subUrl === item.subUrl && existing.priority === item.priority) {
        return false;
      }
    } else {
      item.detectedAt = item.detectedAt || Date.now();
      if (detectedStreams.size >= MAX_DETECTED_STREAMS) {
        const oldestKey = detectedStreams.keys().next().value;
        if (oldestKey) detectedStreams.delete(oldestKey);
      }
    }
    detectedStreams.set(item.url, item);
    return true;
  }

  // ----------------------------------------------------
  // 1. NETWORK SNIFFER: Intercept fetch & XMLHttpRequest
  // ----------------------------------------------------
  function checkUrlForMedia(url, referer) {
    if (!url || typeof url !== 'string') return;
    try {
      const cleanUrl = url.split('#')[0];
      const parsed = new URL(cleanUrl, window.location.href);
      const fullUrl = parsed.href;
      const pathname = parsed.pathname.toLowerCase();

      // Check for subtitles (exclude data:/blob: placeholders and seek-preview thumbnail VTTs like thumbs.vtt)
      const isSubExt = pathname.endsWith('.vtt') || pathname.endsWith('.srt') || /\.(vtt|srt)(\?|&|$)/i.test(fullUrl) || /[?&](format|ext|type)=(vtt|srt)\b/i.test(fullUrl);
      if (isSubExt) {
        if (!isValidSubtitleUrl(fullUrl)) {
          return;
        }
        registerDetectedSubtitle(fullUrl);
        return;
      }

      // Filter out child audio-only manifests (e.g. /a1.m3u8, /a2.m3u8, /a3.m3u8, /audio/...)
      // to ensure we never capture just the standalone audio stream instead of the full video
      if (
        /\/a\d+\.m3u8/i.test(pathname) ||
        /\/audio(\/|\.|\?)/i.test(fullUrl) ||
        /_audio\.m3u8/i.test(pathname)
      ) {
        return;
      }

      // Check for video streams (HLS .m3u8, DASH .mpd, direct MP4/MKV/WEBM/MOV)
      const isHls = pathname.endsWith('.m3u8') || fullUrl.includes('.m3u8?');
      const isDash = pathname.endsWith('.mpd') || fullUrl.includes('.mpd?');
      const isVideo = pathname.endsWith('.mp4') || pathname.endsWith('.mkv') || pathname.endsWith('.webm') || pathname.endsWith('.mov') || fullUrl.includes('.mp4?') || fullUrl.includes('.mkv?') || fullUrl.includes('.webm?');

      if (isHls || isDash || isVideo) {
        // Exclude tiny ad clips or tracking beacons
        if (pathname.includes('/ads/') || pathname.includes('telemetry') || pathname.includes('/beacon')) return;

        let priority = 50;
        let mediaType = isDash ? 'DASH (.mpd)' : 'HLS (.m3u8)';

        if (pathname.endsWith('.mkv')) {
          mediaType = 'MKV';
          priority = 95;
        } else if (pathname.endsWith('.mp4') || pathname.endsWith('.webm') || pathname.endsWith('.mov')) {
          mediaType = 'MP4';
          priority = 90;
        } else if (isHls || isDash) {
          if (pathname.includes('master') || pathname.includes('playlist') || pathname.includes('index') || isDash) {
            priority = 100; // Multivariant master manifests with full 1080p video + audio
          } else {
            priority = 60;
          }
        }

        const bestSub = getBestSubtitleUrl();

        const item = {
          url: fullUrl,
          subUrl: bestSub,
          title: cleanPageTitle(),
          referer: referer || (isTop ? window.location.href : document.referrer || window.location.href),
          type: mediaType,
          priority: priority,
          detectedAt: Date.now()
        };

        if (recordStream(item)) {
          broadcastFoundStreams();
        }
      }
    } catch (_) {}
  }

  function registerDetectedSubtitle(rawUrl, hintLabel = '', hintLang = '') {
    if (!isValidSubtitleUrl(rawUrl)) return;
    try {
      const fullUrl = new URL(rawUrl.trim(), window.location.href).href;
      const existing = detectedSubtitles.get(fullUrl);
      const lower = fullUrl.toLowerCase();
      const langNorm = String(hintLang || '').trim().toLowerCase();
      const isEnglish = langNorm === 'en' || langNorm === 'eng' || langNorm.startsWith('en-')
        || (hintLabel && hintLabel.toLowerCase().includes('english'))
        || /(^|\/|[-_?&=])(eng|en|en[-_]us|en[-_]gb|english)(\.|\/|[-_?&=$]|$)/i.test(lower);
      // Never overwrite richer label/lang metadata (e.g. from /wyzie JSON catalog) with empty resource-timing hints
      if (existing && !hintLabel && !hintLang) {
        return;
      }
      const nextLabel = hintLabel || (existing && existing.label) || (isEnglish ? 'English' : 'Subtitle');
      const nextLang = (isEnglish ? 'en' : langNorm) || (existing && existing.lang) || '';
      if (existing && existing.label === nextLabel && existing.lang === nextLang) {
        return;
      }
      const subData = {
        url: fullUrl,
        label: nextLabel,
        lang: nextLang
      };
      detectedSubtitles.set(fullUrl, subData);
      broadcastFoundStreams();
      if (!isTop) {
        try {
          window.top.postMessage({
            type: 'VIDDOR_SUBTITLE_DETECTED',
            payload: subData
          }, '*');
        } catch (_) {}
      }
    } catch (_) {}
  }

  function isSubtitleContentText(txt) {
    if (!txt || typeof txt !== 'string' || txt.length < 16) return false;
    const head = txt.slice(0, 1024).replace(/^\uFEFF/, '').trimStart();
    if (/^<!doctype|^<html/i.test(head)) return false;
    return /^WEBVTT\b/i.test(head) || /\d{1,2}:\d{2}:\d{2}[.,]\d{3}\s*-->\s*\d{1,2}:\d{2}:\d{2}[.,]\d{3}/.test(head);
  }

  function extractSubtitlesFromJsonCatalog(jsonText, baseUrl) {
    if (!jsonText || typeof jsonText !== 'string') return;
    const trimmed = jsonText.trim();
    if (!trimmed || (trimmed[0] !== '[' && trimmed[0] !== '{')) return;
    try {
      const parsed = JSON.parse(trimmed);
      let list = null;
      if (Array.isArray(parsed)) {
        list = parsed;
      } else if (parsed && typeof parsed === 'object') {
        for (const k of ['subtitles', 'tracks', 'captions', 'data', 'results']) {
          if (Array.isArray(parsed[k])) {
            list = parsed[k];
            break;
          }
        }
      }
      if (!list || !list.length) return;
      for (const item of list) {
        if (!item || typeof item !== 'object') continue;
        const rawU = item.url || item.file || item.src;
        if (!rawU || typeof rawU !== 'string') continue;
        const lang = String(item.language || item.lang || item.srclang || '').trim();
        const label = String(item.display || item.label || item.name || '').trim();
        if (!lang && !label && !/\.(vtt|srt)(\?|$)/i.test(rawU) && !/wyzie|sub|caption/i.test(rawU)) continue;
        const absU = new URL(rawU, baseUrl).href;
        registerDetectedSubtitle(absU, label, lang);
      }
    } catch (_) {}
  }

  const MAX_SUB_SNIFF_BYTES = 2 * 1024 * 1024;

  // Intercept XHR (catches .vtt/.srt, extensionless text/plain SRT/VTT like /wyzie/<token>, and JSON subtitle catalogs like /wyzie?id=...)
  const origOpen = XMLHttpRequest.prototype.open;
  XMLHttpRequest.prototype.open = function (method, url) {
    this._viddorUrl = url;
    return origOpen.apply(this, arguments);
  };
  const origSend = XMLHttpRequest.prototype.send;
  XMLHttpRequest.prototype.send = function () {
    const reqUrl = this._viddorUrl;
    if (reqUrl) checkUrlForMedia(reqUrl, window.location.href);
    this.addEventListener('load', () => {
      try {
        if (!reqUrl) return;
        const finalUrl = this.responseURL || reqUrl;
        const ct = (this.getResponseHeader('content-type') || '').toLowerCase();
        const cl = parseInt(this.getResponseHeader('content-length') || '0', 10);
        if (ct.includes('text/vtt') || ct.includes('subrip') || ct.includes('text/srt')) {
          registerDetectedSubtitle(finalUrl);
          return;
        }
        if (cl > MAX_SUB_SNIFF_BYTES) return;
        const looksLikeSubApi = /(wyzie|sub(?:title)?s?|caption|opensubtitle|track)/i.test(finalUrl);
        if ((this.responseType === '' || this.responseType === 'text') && (looksLikeSubApi || ct.includes('text/plain'))) {
          const body = this.responseText || '';
          if (body.length > MAX_SUB_SNIFF_BYTES) return;
          if ((ct.includes('text/plain') || ct === '' || looksLikeSubApi) && isSubtitleContentText(body)) {
            registerDetectedSubtitle(finalUrl);
          } else if (ct.includes('application/json') && looksLikeSubApi) {
            extractSubtitlesFromJsonCatalog(body, finalUrl);
          }
        }
      } catch (_) {}
    }, { once: true });
    return origSend.apply(this, arguments);
  };

  // Intercept fetch (catches .vtt/.srt, extensionless text/plain SRT/VTT like /wyzie/<token>, and JSON subtitle catalogs like /wyzie?id=...)
  if (window.fetch) {
    const origFetch = window.fetch;
    window.fetch = function (input) {
      const url = typeof input === 'string' ? input : (input && input.url ? input.url : null);
      if (url) checkUrlForMedia(url, window.location.href);
      const p = origFetch.apply(this, arguments);
      if (url && p && typeof p.then === 'function') {
        p.then(resp => {
          try {
            if (!resp || !resp.ok) return;
            const finalUrl = resp.url || url;
            const ct = (resp.headers && resp.headers.get('content-type') || '').toLowerCase();
            const cl = parseInt((resp.headers && resp.headers.get('content-length')) || '0', 10);
            if (ct.includes('text/vtt') || ct.includes('subrip') || ct.includes('text/srt')) {
              registerDetectedSubtitle(finalUrl);
              return;
            }
            if (cl > MAX_SUB_SNIFF_BYTES) return;
            const looksLikeSubApi = /(wyzie|sub(?:title)?s?|caption|opensubtitle|track)/i.test(finalUrl);
            if ((ct.includes('text/plain') && looksLikeSubApi) || (ct.includes('application/json') && looksLikeSubApi)) {
              resp.clone().text().then(body => {
                if (!body || body.length > MAX_SUB_SNIFF_BYTES) return;
                if (ct.includes('application/json')) {
                  extractSubtitlesFromJsonCatalog(body, finalUrl);
                } else if (isSubtitleContentText(body)) {
                  registerDetectedSubtitle(finalUrl);
                }
              }).catch(() => {});
            }
          } catch (_) {}
        }).catch(() => {});
      }
      return p;
    };
  }

  // ----------------------------------------------------
  // 2. DOM SNIFFER: Monitor <video>, <source>, <track>
  // ----------------------------------------------------
  function scanDOM() {
    try {
      // Catch NEW media and subtitle URLs from Resource Timing API once per URL (avoids 1.5s IPC storms)
      if (window.performance && typeof performance.getEntriesByType === 'function') {
        const resEntries = performance.getEntriesByType('resource');
        for (let i = 0; i < resEntries.length; i++) {
          const entryName = resEntries[i] && resEntries[i].name;
          if (!entryName || !isHttpUrl(entryName) || seenResourceUrls.has(entryName)) continue;
          seenResourceUrls.add(entryName);
          if (/\.(vtt|srt|m3u8|mpd|mp4|mkv|webm)(\?|$)/i.test(entryName)) {
            checkUrlForMedia(entryName, isTop ? window.location.href : document.referrer || window.location.href);
          } else if (/\/wyzie(\/[A-Za-z0-9_-]{20,}|\?[^#]*\bid=)/i.test(entryName)) {
            registerDetectedSubtitle(entryName);
          }
        }
      }

      // Find subtitles <track> (ignore empty data:text/vtt or blob: placeholders)
      const tracks = document.querySelectorAll('track[src]');
      tracks.forEach(t => {
        const src = t.src || t.getAttribute('src');
        if (src && isValidSubtitleUrl(src)) {
          const abs = new URL(src, window.location.href).href;
          const label = t.label || t.srclang || 'Subtitle';
          const isEng = (t.srclang || '').toLowerCase().startsWith('en') || (t.label || '').toLowerCase().includes('english');
          detectedSubtitles.set(abs, { url: abs, label: label, lang: t.srclang || (isEng ? 'en' : '') });
        }
      });

      // Find videos
      const videoEls = document.querySelectorAll('video');
      videoEls.forEach(v => {
        const src = v.currentSrc || v.src || v.getAttribute('src');
        if (src && !src.startsWith('blob:') && !src.startsWith('data:')) {
          checkUrlForMedia(src, isTop ? window.location.href : document.referrer || window.location.href);
        }
      });

      const sources = document.querySelectorAll('video source[src]');
      sources.forEach(s => {
        const src = s.src || s.getAttribute('src');
        if (src && !src.startsWith('blob:') && !src.startsWith('data:')) {
          checkUrlForMedia(src, isTop ? window.location.href : document.referrer || window.location.href);
        }
      });

      // Helper for embedded provider URLs when <video> uses encrypted/MSE blob: playback
      const registerProviderEmbed = (embedUrl, labelType) => {
        if (!embedUrl || detectedStreams.has(embedUrl)) return;
        const item = {
          url: embedUrl,
          subUrl: getBestSubtitleUrl(),
          title: cleanPageTitle(),
          referer: isTop ? window.location.href : document.referrer || window.location.href,
          type: labelType || 'Embed',
          priority: 40,
          detectedAt: Date.now()
        };
        detectedStreams.set(embedUrl, item);
        broadcastFoundStreams();
      };

      // Scan Mux, Cloudflare Stream, Wistia, Lite-YouTube Web Components & Provider Iframes
      document.querySelectorAll('mux-player[playback-id], mux-video[playback-id]').forEach(el => {
        const pid = el.getAttribute('playback-id');
        if (pid) checkUrlForMedia(`https://stream.mux.com/${pid}.m3u8`, window.location.href);
      });
      document.querySelectorAll('stream[src]').forEach(el => {
        const uid = el.getAttribute('src');
        if (uid && /^[a-f0-9]{32}$/i.test(uid)) {
          checkUrlForMedia(`https://cloudflarestream.com/${uid}/manifest/video.m3u8`, window.location.href);
        }
      });
      document.querySelectorAll('[class*="wistia_async_"], [data-wistia-id]').forEach(el => {
        const m = (el.className || '').match(/wistia_async_([a-zA-Z0-9]{8,16})/);
        const wid = el.getAttribute('data-wistia-id') || (m ? m[1] : '');
        if (wid) registerProviderEmbed(`https://fast.wistia.net/embed/iframe/${wid}`, 'Wistia');
      });
      document.querySelectorAll('lite-youtube[videoid]').forEach(el => {
        const yid = el.getAttribute('videoid');
        if (yid) registerProviderEmbed(`https://www.youtube.com/watch?v=${yid}`, 'YouTube');
      });
      document.querySelectorAll('iframe[src]').forEach(fr => {
        const fsrc = fr.getAttribute('src') || '';
        if (/player\.vimeo\.com\/video\/|fast\.wistia\.(?:com|net)\/embed\/|iframe\.mediadelivery\.net\/|loom\.com\/embed\//i.test(fsrc)) {
          registerProviderEmbed(new URL(fsrc, window.location.href).href, 'Embed');
        }
      });
    } catch (_) {}
  }

  function getBestSubtitleUrl() {
    // Score subtitles: prefer English (eng/en/english), then prefer .vtt over .srt
    let bestUrl = '';
    let bestScore = -1;
    for (const [subUrl, info] of detectedSubtitles.entries()) {
      const lower = subUrl.toLowerCase();
      const isEng = info.lang === 'en'
        || (info.label && info.label.toLowerCase().includes('english'))
        || /(^|\/|[-_?&=])(eng|en|en[-_]us|en[-_]gb|english)(\.|\/|[-_?&=$]|$)/i.test(lower);
      const isVtt = /\.vtt(\?|&|$)/i.test(lower) || /[?&](format|ext|type)=vtt\b/i.test(lower);
      const score = (isEng ? 10 : 0) + (isVtt ? 1 : 0);
      if (score > bestScore) {
        bestScore = score;
        bestUrl = subUrl;
      }
    }
    return bestUrl;
  }

  function cleanPageTitle() {
    let t = document.title || 'Movie Stream';
    // Remove common streaming junk like "Watch ... Free HD Online"
    t = t.replace(/watch\s+/i, '')
         .replace(/\s*-\s*free\s+online.*/i, '')
         .replace(/\s*\|\s*cineby.*/i, '')
         .replace(/\s*\|\s*fmovies.*/i, '')
         .replace(/\s*-\s*123movies.*/i, '')
         .replace(/full\s+movie\s+hd/i, '')
         .replace(/online\s+free/i, '')
         .trim();
    return t || 'Stream';
  }

  // ----------------------------------------------------
  // 3. CROSS-FRAME RELAY (PostMessage)
  // ----------------------------------------------------
  function broadcastFoundStreams() {
    const bestSub = getBestSubtitleUrl();

    // Update existing streams with subtitle if found later
    for (const [url, item] of detectedStreams.entries()) {
      if (!item.subUrl && bestSub) item.subUrl = bestSub;
    }

    if (!isTop) {
      // Send streams up to top window
      for (const item of detectedStreams.values()) {
        try {
          window.top.postMessage({
            type: 'VIDDOR_SNIFFER_DETECTED',
            payload: item
          }, '*');
        } catch (_) {}
      }
    } else {
      updateTopHUD();
    }
  }

  if (!isTop) {
    window.addEventListener('message', (event) => {
      if (event.data && event.data.type === 'VIDDOR_RESET_STREAMS') {
        detectedStreams.clear();
        detectedSubtitles.clear();
      }
    });
  }

  // ----------------------------------------------------
  // 4. TOP WINDOW FLOATING HUD & CONTROLS
  // ----------------------------------------------------
  if (isTop) {
    let isExpanded = false;
    let userEditedTitle = '';
    let activeStream = null;
    let selectedStreamUrl = '';
    let lastRouteHref = window.location.href;
    let titleObserverAttached = false;

    function clearAllDetectedStreams() {
      detectedStreams.clear();
      detectedSubtitles.clear();
      seenResourceUrls.clear();
      userEditedTitle = '';
      activeStream = null;
      selectedStreamUrl = '';
      isExpanded = false;
      const hud = document.getElementById('viddor-sniffer-hud');
      if (hud) hud.innerHTML = '';
      document.querySelectorAll('iframe').forEach((frame) => {
        try {
          frame.contentWindow.postMessage({ type: 'VIDDOR_RESET_STREAMS' }, '*');
        } catch (_) {}
      });
    }

    function resetStreamsForRouteChange() {
      const nextHref = window.location.href;
      if (nextHref === lastRouteHref) return;
      lastRouteHref = nextHref;
      clearAllDetectedStreams();
      setTimeout(scanDOM, 300);
      setTimeout(scanDOM, 1000);
    }

    // Hook SPA history navigation (LearnWorlds, YouTube, React/Vue SPAs)
    ['pushState', 'replaceState'].forEach((fnName) => {
      const orig = history[fnName];
      if (typeof orig === 'function') {
        history[fnName] = function () {
          const ret = orig.apply(this, arguments);
          setTimeout(resetStreamsForRouteChange, 50);
          return ret;
        };
      }
    });
    window.addEventListener('popstate', () => setTimeout(resetStreamsForRouteChange, 50));
    window.addEventListener('hashchange', () => setTimeout(resetStreamsForRouteChange, 50));
    setInterval(resetStreamsForRouteChange, 800);

    // Sync title updates safely after <title> exists (document-start safe)
    function attachTitleObserver() {
      if (titleObserverAttached || typeof MutationObserver === 'undefined') return;
      const titleEl = document.querySelector('title');
      if (!titleEl) return;
      titleObserverAttached = true;
      new MutationObserver(() => {
        if (userEditedTitle) return;
        const freshTitle = cleanPageTitle();
        for (const item of detectedStreams.values()) {
          item.title = freshTitle;
        }
        const existingInput = document.getElementById('viddor-title-input');
        if (existingInput) existingInput.value = freshTitle;
      }).observe(titleEl, { childList: true, subtree: true, characterData: true });
    }
    if (document.readyState === 'loading') {
      document.addEventListener('DOMContentLoaded', attachTitleObserver, { once: true });
    } else {
      attachTitleObserver();
    }

    window.addEventListener('message', (event) => {
      if (event.data && event.data.type === 'VIDDOR_SNIFFER_DETECTED') {
        const item = event.data.payload;
        if (!item || !isHttpUrl(item.url)) return;
        const safeRef = isHttpUrl(item.referer) ? item.referer : window.location.href;
        const sanitized = {
          url: item.url.trim(),
          subUrl: isValidSubtitleUrl(item.subUrl) ? item.subUrl.trim() : getBestSubtitleUrl(),
          title: cleanPageTitle(),
          referer: safeRef,
          type: String(item.type || 'Stream').slice(0, 24),
          priority: Number.isFinite(Number(item.priority)) ? Number(item.priority) : 50,
          detectedAt: Date.now()
        };
        if (recordStream(sanitized)) {
          updateTopHUD();
        }
      } else if (event.data && event.data.type === 'VIDDOR_SUBTITLE_DETECTED') {
        const sub = event.data.payload;
        if (sub && isValidSubtitleUrl(sub.url)) {
          const existing = detectedSubtitles.get(sub.url);
          if (!existing || sub.label || sub.lang) {
            detectedSubtitles.set(sub.url, {
              url: sub.url.trim(),
              label: String(sub.label || (existing && existing.label) || 'Subtitle').slice(0, 48),
              lang: String(sub.lang || (existing && existing.lang) || '').slice(0, 12)
            });
          }
          const bestSub = getBestSubtitleUrl();
          for (const sItem of detectedStreams.values()) {
            if (!sItem.subUrl && bestSub) sItem.subUrl = bestSub;
          }
          updateTopHUD();
        }
      }
    });

    // Create persistent Floating HUD container (safe at document-start before <body> exists)
    function ensureHUDContainer() {
      let hud = document.getElementById('viddor-sniffer-hud');
      if (!hud) {
        const parent = document.body || document.documentElement;
        if (!parent) return null;
        hud = document.createElement('div');
        hud.id = 'viddor-sniffer-hud';
        hud.style.cssText = `
          position: fixed;
          bottom: 20px;
          right: 20px;
          z-index: 2147483647;
          font-family: -apple-system, BlinkMacSystemFont, "Segoe UI", Roboto, sans-serif;
          font-size: 13px;
          color: #ffffff;
        `;
        parent.appendChild(hud);
      }
      return hud;
    }

    function updateTopHUD() {
      if (detectedStreams.size === 0) return;
      const hud = ensureHUDContainer();
      if (!hud) return;
      attachTitleObserver();
      const streamsArr = Array.from(detectedStreams.values());
      // Prioritize multivariant master manifests (.m3u8) and full direct video containers (.mkv, .mp4), breaking ties by newest
      streamsArr.sort((a, b) => ((b.priority || 50) - (a.priority || 50)) || ((b.detectedAt || 0) - (a.detectedAt || 0)));
      const current = (selectedStreamUrl && detectedStreams.get(selectedStreamUrl)) || streamsArr[0];
      activeStream = current;
      const bestSub = getBestSubtitleUrl();
      if (!current.subUrl && bestSub) current.subUrl = bestSub;

      if (!isExpanded) {
        // Collapsed Badge
        hud.innerHTML = `
          <div id="viddor-pill" style="
            display: flex;
            align-items: center;
            gap: 8px;
            background: linear-gradient(135deg, #059669, #10b981);
            padding: 9px 14px;
            border-radius: 9999px;
            box-shadow: 0 10px 25px -5px rgba(16, 185, 129, 0.5), 0 8px 10px -6px rgba(0, 0, 0, 0.4);
            cursor: pointer;
            border: 1.5px solid rgba(255, 255, 255, 0.3);
            transition: all 0.2s ease;
            user-select: none;
          ">
            <svg width="18" height="18" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2.5" stroke-linecap="round" stroke-linejoin="round">
              <path d="M21 15v4a2 2 0 0 1-2 2H5a2 2 0 0 1-2-2v-4"></path>
              <polyline points="7 10 12 15 17 10"></polyline>
              <line x1="12" y1="15" x2="12" y2="3"></line>
            </svg>
            <span style="font-weight: 700; letter-spacing: 0.02em;">Viddor Grabber</span>
            <span style="background: rgba(0,0,0,0.3); padding: 1px 7px; border-radius: 9999px; font-size: 11px; font-weight: 800;">
              ${streamsArr.length}
            </span>
          </div>
        `;
        document.getElementById('viddor-pill').onclick = () => {
          isExpanded = true;
          updateTopHUD();
        };
      } else {
        // Expanded Panel - if already rendered, preserve title input state and avoid focus loss
        const existingInput = document.getElementById('viddor-title-input');
        if (existingInput) {
          const streamInfoEl = document.getElementById('viddor-stream-info');
          if (streamInfoEl) {
            const shortLive = current.url.length > 55 ? current.url.substring(0, 52) + '...' : current.url;
            streamInfoEl.innerHTML = `<span style="color: #38bdf8; font-weight: 700;">${escapeHtml(current.type)}:</span> ${escapeHtml(shortLive)}`;
          }
          const subEl = document.getElementById('viddor-sub-display');
          if (subEl) {
            subEl.textContent = current.subUrl ? '✅ Companion Subtitle Detected' : '❌ No Subtitles Found';
            subEl.style.color = current.subUrl ? '#34d399' : '#94a3b8';
          }
          if (!userEditedTitle) {
            existingInput.value = current.title;
          }
          return;
        }

        const displayTitle = userEditedTitle || current.title;
        const shortUrl = current.url.length > 55 ? current.url.substring(0, 52) + '...' : current.url;
        const subDisplay = current.subUrl ? '✅ Companion Subtitle Detected' : '❌ No Subtitles Found';

        hud.innerHTML = `
          <div style="
            background: #0f172a;
            border: 1px solid #334155;
            border-radius: 14px;
            padding: 16px;
            width: 330px;
            box-shadow: 0 20px 30px -10px rgba(0, 0, 0, 0.7);
            display: flex;
            flex-direction: column;
            gap: 12px;
          ">
            <!-- Header -->
            <div style="display: flex; justify-content: space-between; align-items: center; border-bottom: 1px solid #1e293b; padding-bottom: 8px;">
              <div style="display: flex; align-items: center; gap: 6px;">
                <span style="width: 8px; height: 8px; background: #10b981; border-radius: 50%;"></span>
                <span style="font-weight: 700; color: #f8fafc;">Viddor Stream Ready</span>
              </div>
              <div style="display: flex; align-items: center; gap: 6px;">
                <button id="viddor-clear-btn" title="Clear detected streams" style="background: #1e293b; border: 1px solid #334155; color: #94a3b8; border-radius: 5px; padding: 2px 6px; cursor: pointer; font-size: 10px;">Clear</button>
                <button id="viddor-close-btn" style="background: none; border: none; color: #94a3b8; cursor: pointer; font-size: 16px;">✕</button>
              </div>
            </div>

            ${streamsArr.length > 1 ? `
            <div>
              <div style="font-size: 10px; color: #94a3b8; text-transform: uppercase; font-weight: 600; margin-bottom: 3px;">Detected Streams (${streamsArr.length})</div>
              <select id="viddor-stream-select" style="width: 100%; box-sizing: border-box; background: #1e293b; border: 1px solid #334155; color: #f8fafc; border-radius: 6px; padding: 4px 6px; font-size: 11px;">
                ${streamsArr.map((st, idx) => {
                  const lbl = `${st.type} #${idx + 1} — ${st.url.length > 36 ? st.url.slice(0, 33) + '...' : st.url}`;
                  return `<option value="${escapeHtml(st.url)}" ${st.url === current.url ? 'selected' : ''}>${escapeHtml(lbl)}</option>`;
                }).join('')}
              </select>
            </div>` : ''}

            <!-- Title & Info -->
            <div>
              <div style="font-size: 11px; color: #94a3b8; text-transform: uppercase; font-weight: 600;">Media Title</div>
              <input id="viddor-title-input" value="${escapeHtml(displayTitle)}" style="
                width: 100%; box-sizing: border-box; background: #1e293b; border: 1px solid #334155;
                color: #f8fafc; border-radius: 6px; padding: 5px 8px; font-size: 12px; margin-top: 3px;
              " />
            </div>

            <div style="font-size: 11px; color: #cbd5e1; background: #1e293b; padding: 7px 10px; border-radius: 6px; word-break: break-all;">
              <div id="viddor-stream-info"><span style="color: #38bdf8; font-weight: 700;">${escapeHtml(current.type)}:</span> ${escapeHtml(shortUrl)}</div>
              <div id="viddor-sub-display" style="margin-top: 4px; font-size: 10px; color: ${current.subUrl ? '#34d399' : '#94a3b8'};">${subDisplay}</div>
            </div>

            <!-- Actions -->
            <div id="viddor-refresh-job-box" style="display: none; background: #0c4a6e33; border: 1px solid #0284c766; border-radius: 8px; padding: 7px 8px; gap: 6px; flex-direction: column;">
              <div style="font-size: 10px; color: #7dd3fc; font-weight: 700; text-transform: uppercase;">Update Paused / Failed Job</div>
              <div style="display: flex; gap: 5px;">
                <select id="viddor-refresh-job-select" style="flex: 1; min-width: 0; background: #1e293b; border: 1px solid #334155; color: #f8fafc; border-radius: 5px; padding: 3px 5px; font-size: 11px;"></select>
                <button id="viddor-refresh-job-btn" style="background: #0284c7; color: #fff; border: none; border-radius: 5px; padding: 4px 8px; font-size: 11px; font-weight: 700; cursor: pointer; white-space: nowrap;">Refresh</button>
              </div>
            </div>

            <div style="display: flex; flex-direction: column; gap: 8px; margin-top: 2px;">
              <button id="viddor-quick-queue-btn" style="
                background: #10b981; color: #ffffff; border: none; border-radius: 8px; padding: 9px;
                font-weight: 700; cursor: pointer; display: flex; align-items: center; justify-content: center; gap: 6px;
                transition: background 0.2s;
              ">
                ⚡ 1-Click Send to Viddor
              </button>

              <div style="display: flex; gap: 6px;">
                <button id="viddor-open-tab-btn" style="
                  flex: 1; background: #334155; color: #f8fafc; border: none; border-radius: 6px; padding: 7px;
                  font-size: 11px; font-weight: 600; cursor: pointer;
                ">
                  🌐 Open in Viddor
                </button>
                <button id="viddor-copy-btn" style="
                  flex: 1; background: #334155; color: #f8fafc; border: none; border-radius: 6px; padding: 7px;
                  font-size: 11px; font-weight: 600; cursor: pointer;
                ">
                  📋 Copy Links
                </button>
              </div>
            </div>
          </div>
        `;

        document.getElementById('viddor-close-btn').onclick = () => {
          isExpanded = false;
          updateTopHUD();
        };

        const clearBtn = document.getElementById('viddor-clear-btn');
        if (clearBtn) {
          clearBtn.onclick = () => clearAllDetectedStreams();
        }

        const streamSel = document.getElementById('viddor-stream-select');
        if (streamSel) {
          streamSel.onchange = (e) => {
            selectedStreamUrl = e.target.value;
            const picked = detectedStreams.get(selectedStreamUrl);
            if (picked) {
              activeStream = picked;
              const infoEl = document.getElementById('viddor-stream-info');
              if (infoEl) {
                const shortPicked = picked.url.length > 55 ? picked.url.substring(0, 52) + '...' : picked.url;
                infoEl.innerHTML = `<span style="color: #38bdf8; font-weight: 700;">${escapeHtml(picked.type)}:</span> ${escapeHtml(shortPicked)}`;
              }
            }
          };
        }

        const titleInp = document.getElementById('viddor-title-input');
        if (titleInp) {
          titleInp.oninput = (e) => {
            userEditedTitle = e.target.value;
            if (activeStream) activeStream.title = userEditedTitle;
          };
        }

        // Check Viddor queue for paused/failed jobs so users can 1-click refresh an expired link
        if (typeof GM_xmlhttpRequest !== 'undefined') {
          GM_xmlhttpRequest({
            method: 'GET',
            url: `${VIDDOR_HOST}/api/queue`,
            onload: (res) => {
              try {
                if (res.status < 200 || res.status >= 300) return;
                const data = JSON.parse(res.responseText);
                const jobs = (data.jobs || []).filter(j => j.status === 'paused' || j.status === 'failed');
                const box = document.getElementById('viddor-refresh-job-box');
                const sel = document.getElementById('viddor-refresh-job-select');
                const rBtn = document.getElementById('viddor-refresh-job-btn');
                if (!box || !sel || !rBtn || !jobs.length) return;
                const curTitle = (cleanPageTitle() || '').toLowerCase();
                jobs.sort((a, b) => {
                  const am = curTitle && (a.title || '').toLowerCase().includes(curTitle.slice(0, 12)) ? 0 : 1;
                  const bm = curTitle && (b.title || '').toLowerCase().includes(curTitle.slice(0, 12)) ? 0 : 1;
                  return am - bm;
                });
                sel.innerHTML = jobs.map(j => {
                  const lbl = `${(j.title || j.id).slice(0, 28)} (${Math.round(j.progress || 0)}%)`;
                  return `<option value="${escapeHtml(j.id)}">${escapeHtml(lbl)}</option>`;
                }).join('');
                box.style.display = 'flex';
                rBtn.onclick = () => {
                  const target = activeStream || current;
                  const jid = sel.value;
                  if (!jid || !target) return;
                  rBtn.disabled = true;
                  rBtn.textContent = 'Updating...';
                  GM_xmlhttpRequest({
                    method: 'POST',
                    url: `${VIDDOR_HOST}/api/queue/${encodeURIComponent(jid)}/refresh-link`,
                    headers: { 'Content-Type': 'application/json' },
                    data: JSON.stringify({ url: target.url, custom_referer: target.referer }),
                    onload: (r2) => {
                      if (r2.status >= 200 && r2.status < 300) {
                        rBtn.textContent = 'Resumed!';
                        rBtn.style.background = '#059669';
                        setTimeout(() => { isExpanded = false; updateTopHUD(); }, 1500);
                      } else {
                        rBtn.textContent = 'Failed';
                        rBtn.style.background = '#e11d48';
                        rBtn.disabled = false;
                      }
                    },
                    onerror: () => {
                      rBtn.textContent = 'Error';
                      rBtn.disabled = false;
                    }
                  });
                };
              } catch (_) {}
            }
          });
        }

        // Quick Queue Action
        document.getElementById('viddor-quick-queue-btn').onclick = async () => {
          const target = activeStream || current;
          const btn = document.getElementById('viddor-quick-queue-btn');
          btn.disabled = true;
          btn.textContent = '⏳ Queuing in Viddor...';
          const title = document.getElementById('viddor-title-input').value;
          const subUrl = target.subUrl || getBestSubtitleUrl();

          const formatContainer = (target.type === 'MKV' || target.url.includes('.mkv')) ? 'mkv' : 'mp4';
          const payload = {
            urls: [target.url],
            url: target.url,
            custom_title: title,
            custom_referer: target.referer,
            referer: target.referer,
            subtitle_urls: subUrl ? [subUrl] : [],
            format_container: formatContainer
          };

          const postToViddor = (resolve, reject) => {
            const handleResponse = (status, responseText) => {
              if (status >= 200 && status < 300) {
                resolve();
              } else {
                let errDetail = 'Server error (' + status + ')';
                try {
                  const errJson = JSON.parse(responseText);
                  if (typeof errJson.detail === 'string' && errJson.detail) {
                    errDetail = errJson.detail;
                  } else if (Array.isArray(errJson.detail)) {
                    errDetail = errJson.detail.map(e => (e && e.msg) ? e.msg : JSON.stringify(e)).join('; ') || errDetail;
                  } else if (errJson.detail && typeof errJson.detail === 'object') {
                    errDetail = errJson.detail.message || errJson.detail.raw_error || errDetail;
                  }
                } catch (_) {}
                reject(new Error(errDetail));
              }
            };

            if (typeof GM_xmlhttpRequest !== 'undefined') {
              GM_xmlhttpRequest({
                method: 'POST',
                url: `${VIDDOR_HOST}/api/download`,
                headers: { 'Content-Type': 'application/json' },
                data: JSON.stringify(payload),
                onload: (res) => handleResponse(res.status, res.responseText),
                onerror: (err) => reject(new Error('Network error connecting to Viddor'))
              });
            } else {
              fetch(`${VIDDOR_HOST}/api/download`, {
                method: 'POST',
                headers: { 'Content-Type': 'application/json' },
                body: JSON.stringify(payload)
              })
              .then(res => res.text().then(t => handleResponse(res.status, t)))
              .catch(err => reject(new Error(err.message)));
            }
          };

          postToViddor(
            () => {
              btn.textContent = '✅ Download Queued!';
              btn.style.background = '#059669';
              setTimeout(() => {
                isExpanded = false;
                updateTopHUD();
              }, 1800);
            },
            (err) => {
              btn.textContent = '❌ ' + (err.message || 'Failed to queue');
              btn.style.background = '#e11d48';
              btn.disabled = false;
            }
          );
        };

        // Open in Web UI (use repeated &sub= params and stay within safe URL length)
        document.getElementById('viddor-open-tab-btn').onclick = () => {
          const target = activeStream || current;
          const title = document.getElementById('viddor-title-input').value;
          const subUrl = target.subUrl || getBestSubtitleUrl();
          const params = new URLSearchParams({
            url: target.url,
            title: title.slice(0, 140),
            ref: target.referer
          });
          if (subUrl) {
            params.append('sub', subUrl);
          }
          window.open(`${VIDDOR_HOST}/?${params.toString()}`, '_blank');
        };

        // Copy Links
        document.getElementById('viddor-copy-btn').onclick = () => {
          const target = activeStream || current;
          const subUrl = target.subUrl || getBestSubtitleUrl();
          const text = target.url + (subUrl ? '\n' + subUrl : '');
          if (typeof GM_setClipboard !== 'undefined') {
            GM_setClipboard(text);
          } else if (navigator.clipboard && navigator.clipboard.writeText) {
            navigator.clipboard.writeText(text).catch(() => {});
          }
          const copyBtn = document.getElementById('viddor-copy-btn');
          copyBtn.textContent = '✅ Copied!';
          setTimeout(() => { copyBtn.textContent = '📋 Copy Links'; }, 1500);
        };
      }
    }
  }

  // ----------------------------------------------------
  // 5. LIFECYCLE INITIALIZER & PERIODIC SCANNER
  // ----------------------------------------------------
  if (document.readyState === 'loading') {
    document.addEventListener('DOMContentLoaded', () => {
      scanDOM();
      setInterval(scanDOM, 1500);
    });
  } else {
    scanDOM();
    setInterval(scanDOM, 1500);
  }
})();
