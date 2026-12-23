/* OpenCard maintenance mode overlay — shared client script
 * Service id: blog
 * - Checks https://koreabrawl.duckdns.org/api/public/maintenance once on load and
 *   periodically afterwards (15s while shown, 60s while hidden).
 * - Fail-open: any timeout/error/parse failure leaves the normal page untouched.
 * - /admin paths are always exempt (admin console must stay usable).
 */
(function () {
  'use strict';
  try {
    if (window.__ocMaintModeLoaded) return;
    window.__ocMaintModeLoaded = true;

    var SERVICE_ID = 'blog';
    var API_URL = 'https://koreabrawl.duckdns.org/api/public/maintenance';
    var OVERLAY_ID = 'oc-maintenance-overlay';
    var STYLE_ID = 'oc-maintenance-style';
    var DEF_TITLE = { ko: '서비스 점검 중입니다', en: 'Service Under Maintenance' };
    var DEF_MESSAGE = {
      ko: '보다 안정적인 서비스를 위해 점검을 진행하고 있습니다. 잠시 후 다시 시도해 주세요.',
      en: 'We are performing maintenance to improve our service. Please try again shortly.'
    };
    var LABEL = {
      retry: { ko: '다시 확인', en: 'Check again' },
      status: { ko: '서비스 상태 확인', en: 'Service status' }
    };

    var path = '/';
    try { path = location.pathname || '/'; } catch (e) { path = '/'; }
    if (path === '/admin' || path === '/admin.html' || path.indexOf('/admin/') === 0) return;

    var current = null;
    var lang = null;
    var host = null;
    var els = null;
    var prevOverflow = null;
    var lastFetch = 0;
    var timer = null;
    var inflight = false;

    function autoLang() {
      try {
        var l = (document.documentElement.lang || '').toLowerCase();
        if (!l) {
          var n = (navigator.languages && navigator.languages[0]) || navigator.language || 'ko';
          l = String(n).toLowerCase();
        }
        return l.indexOf('ko') === 0 ? 'ko' : 'en';
      } catch (e) { return 'ko'; }
    }
    function curLang() { return lang || autoLang(); }

    function pickText(v, fb) {
      var o = { ko: fb.ko, en: fb.en };
      if (v && typeof v === 'object') {
        if (typeof v.ko === 'string' && v.ko) o.ko = v.ko;
        if (typeof v.en === 'string' && v.en) o.en = v.en;
      }
      return o;
    }

    function activeFor(d) {
      if (!d || d.ok !== true) return null;
      var svcs = d.services && typeof d.services === 'object' ? d.services : null;
      var st = svcs ? svcs[SERVICE_ID] : null;
      var on = (st && typeof st.enabled === 'boolean') ? st.enabled : d.globalEnabled === true;
      if (!on) return null;
      var title = pickText(st && st.title, pickText(d.title, DEF_TITLE));
      var message = pickText(st && st.message, pickText(d.message, DEF_MESSAGE));
      var end = (st && st.estimatedEnd) || d.estimatedEnd || null;
      return { title: title, message: message, estimatedEnd: end };
    }

    function fmtEnd(iso, l) {
      if (!iso) return '';
      var d = new Date(iso);
      if (isNaN(d.getTime())) return '';
      var s;
      try {
        s = new Intl.DateTimeFormat(l === 'ko' ? 'ko-KR' : 'en-US', {
          timeZone: 'Asia/Seoul', year: 'numeric', month: 'short', day: 'numeric',
          hour: '2-digit', minute: '2-digit', hour12: false
        }).format(d);
      } catch (e) {
        s = String(iso).replace('T', ' ').slice(0, 16) + ' UTC';
      }
      return l === 'ko' ? ('예상 복구 시각: ' + s + ' (KST)') : ('Estimated completion: ' + s + ' (KST)');
    }

    function ensureStyle() {
      if (document.getElementById(STYLE_ID)) return;
      var css = ''
        + '#oc-maintenance-overlay{box-sizing:border-box;position:fixed;top:0;left:0;right:0;bottom:0;width:100%;height:100%;z-index:2147483000;display:-webkit-box;display:flex;-webkit-box-align:center;align-items:center;-webkit-box-pack:center;justify-content:center;padding:20px;background:rgba(232,238,247,.94);-webkit-backdrop-filter:blur(8px);backdrop-filter:blur(8px);font-family:"Noto Sans KR",system-ui,-apple-system,"Segoe UI","Malgun Gothic",sans-serif;line-height:1.6;color:#16202e;overflow-y:auto;-webkit-overflow-scrolling:touch}'
        + '#oc-maintenance-overlay *{box-sizing:border-box}'
        + '#oc-maintenance-overlay .ocmm-card{width:100%;max-width:520px;background:#fff;border:1px solid #d6dde8;border-radius:24px;padding:28px 26px 24px;box-shadow:0 20px 60px rgba(22,32,46,.16);text-align:center;margin:auto}'
        + '#oc-maintenance-overlay .ocmm-top{display:flex;align-items:center;justify-content:space-between;gap:10px;margin-bottom:18px}'
        + '#oc-maintenance-overlay .ocmm-brand{display:inline-flex;align-items:center;gap:8px;font-weight:800;font-size:15px;letter-spacing:-.02em;color:#16202e}'
        + '#oc-maintenance-overlay .ocmm-mark{display:inline-block;width:26px;height:17px;border-radius:5px;background:#2f5bff;position:relative}'
        + '#oc-maintenance-overlay .ocmm-mark:after{content:"";position:absolute;left:3px;top:4px;width:8px;height:5px;border-radius:2px;background:rgba(255,255,255,.8)}'
        + '#oc-maintenance-overlay .ocmm-lang{display:inline-flex;gap:4px;background:#eef2f8;border-radius:999px;padding:3px}'
        + '#oc-maintenance-overlay .ocmm-lang button{border:0;background:transparent;color:#5b6678;font:inherit;font-size:12px;font-weight:700;padding:4px 10px;border-radius:999px;cursor:pointer;line-height:1.4;min-height:0;min-width:0}'
        + '#oc-maintenance-overlay .ocmm-lang button.ocmm-on{background:#fff;color:#16202e;box-shadow:0 1px 3px rgba(22,32,46,.15)}'
        + '#oc-maintenance-overlay .ocmm-icon{width:64px;height:64px;margin:2px auto 14px;border-radius:20px;background:#fff6e5;color:#b26a00;display:flex;align-items:center;justify-content:center;font-size:32px;line-height:1}'
        + '#oc-maintenance-overlay h1{font-size:22px;font-weight:800;letter-spacing:-.03em;margin:0 0 10px;padding:0;color:#16202e;line-height:1.35;border:0;background:none}'
        + '#oc-maintenance-overlay .ocmm-msg{font-size:15px;color:#3d495c;margin:0 0 16px;white-space:pre-line;word-break:keep-all;overflow-wrap:anywhere}'
        + '#oc-maintenance-overlay .ocmm-end{display:none;font-size:13px;font-weight:700;color:#8a5300;background:#fff6e5;border:1px solid #f5d79a;border-radius:12px;padding:9px 12px;margin:0 0 16px;word-break:keep-all}'
        + '#oc-maintenance-overlay .ocmm-end.ocmm-show{display:block}'
        + '#oc-maintenance-overlay .ocmm-actions{display:flex;gap:8px;justify-content:center;flex-wrap:wrap}'
        + '#oc-maintenance-overlay .ocmm-btn{display:inline-flex;align-items:center;justify-content:center;min-height:42px;padding:9px 18px;border-radius:999px;border:1px solid #d6dde8;background:#fff;color:#16202e;font:inherit;font-size:14px;font-weight:700;text-decoration:none;cursor:pointer;line-height:1.4}'
        + '#oc-maintenance-overlay .ocmm-btn.ocmm-primary{background:#16202e;border-color:#16202e;color:#fff}'
        + '@media (prefers-color-scheme: dark){'
        + '#oc-maintenance-overlay{background:rgba(10,15,23,.94);color:#eef2f8}'
        + '#oc-maintenance-overlay .ocmm-card{background:#171e29;border-color:#2a3342;box-shadow:0 20px 60px rgba(0,0,0,.5)}'
        + '#oc-maintenance-overlay .ocmm-brand,#oc-maintenance-overlay h1{color:#eef2f8}'
        + '#oc-maintenance-overlay .ocmm-msg{color:#b7c2d4}'
        + '#oc-maintenance-overlay .ocmm-lang{background:#222b39}'
        + '#oc-maintenance-overlay .ocmm-lang button{color:#9aa6b8}'
        + '#oc-maintenance-overlay .ocmm-lang button.ocmm-on{background:#2f3a4c;color:#eef2f8;box-shadow:none}'
        + '#oc-maintenance-overlay .ocmm-icon{background:#3a2f14;color:#f5c26b}'
        + '#oc-maintenance-overlay .ocmm-end{background:#3a2f14;border-color:#6b5420;color:#f5c26b}'
        + '#oc-maintenance-overlay .ocmm-btn{background:#171e29;border-color:#2a3342;color:#eef2f8}'
        + '#oc-maintenance-overlay .ocmm-btn.ocmm-primary{background:#eef2f8;border-color:#eef2f8;color:#171e29}'
        + '}';
      var st = document.createElement('style');
      st.id = STYLE_ID;
      st.type = 'text/css';
      if (st.styleSheet) st.styleSheet.cssText = css;
      else st.appendChild(document.createTextNode(css));
      (document.head || document.getElementsByTagName('head')[0] || document.documentElement).appendChild(st);
    }

    function build() {
      ensureStyle();
      host = document.createElement('div');
      host.id = OVERLAY_ID;
      host.setAttribute('role', 'dialog');
      host.setAttribute('aria-modal', 'true');
      host.setAttribute('aria-label', 'Maintenance');

      var card = document.createElement('div'); card.className = 'ocmm-card';
      var top = document.createElement('div'); top.className = 'ocmm-top';
      var brand = document.createElement('span'); brand.className = 'ocmm-brand';
      var mark = document.createElement('span'); mark.className = 'ocmm-mark'; brand.appendChild(mark);
      brand.appendChild(document.createTextNode('OpenCard'));
      var langs = document.createElement('span'); langs.className = 'ocmm-lang';
      var bKo = document.createElement('button'); bKo.type = 'button'; bKo.textContent = '한국어';
      var bEn = document.createElement('button'); bEn.type = 'button'; bEn.textContent = 'EN';
      bKo.onclick = function () { lang = 'ko'; render(); };
      bEn.onclick = function () { lang = 'en'; render(); };
      langs.appendChild(bKo); langs.appendChild(bEn);
      top.appendChild(brand); top.appendChild(langs);

      var icon = document.createElement('div'); icon.className = 'ocmm-icon'; icon.setAttribute('aria-hidden', 'true'); icon.textContent = '\uD83D\uDEA7';
      var h = document.createElement('h1'); h.id = 'ocmm-title';
      var msg = document.createElement('p'); msg.id = 'ocmm-msg'; msg.className = 'ocmm-msg';
      var end = document.createElement('div'); end.id = 'ocmm-end'; end.className = 'ocmm-end';
      var actions = document.createElement('div'); actions.className = 'ocmm-actions';
      var retry = document.createElement('button'); retry.type = 'button'; retry.className = 'ocmm-btn ocmm-primary';
      retry.onclick = function () { poll(true); };
      var status = document.createElement('a'); status.className = 'ocmm-btn'; status.href = 'https://status.opencard.uk/'; status.target = '_blank'; status.rel = 'noopener';
      actions.appendChild(retry); actions.appendChild(status);

      card.appendChild(top); card.appendChild(icon); card.appendChild(h); card.appendChild(msg); card.appendChild(end); card.appendChild(actions);
      host.appendChild(card);
      els = { h: h, msg: msg, end: end, retry: retry, status: status, bKo: bKo, bEn: bEn };
      return host;
    }

    function render() {
      if (!current || !els) return;
      var l = curLang();
      els.h.textContent = current.title[l] || current.title.ko || DEF_TITLE.ko;
      els.msg.textContent = current.message[l] || current.message.ko || DEF_MESSAGE.ko;
      var e = fmtEnd(current.estimatedEnd, l);
      els.end.textContent = e;
      els.end.className = 'ocmm-end' + (e ? ' ocmm-show' : '');
      els.retry.textContent = LABEL.retry[l];
      els.status.textContent = LABEL.status[l];
      els.bKo.className = l === 'ko' ? 'ocmm-on' : '';
      els.bEn.className = l === 'en' ? 'ocmm-on' : '';
    }

    function show() {
      if (!host) build();
      if (host.parentNode) { render(); return; }
      var b = document.body;
      if (!b) return;
      try {
        prevOverflow = { h: document.documentElement.style.overflow, b: b.style.overflow };
        document.documentElement.style.overflow = 'hidden';
        b.style.overflow = 'hidden';
      } catch (e) { prevOverflow = null; }
      b.appendChild(host);
      render();
    }

    function hide() {
      if (host && host.parentNode) host.parentNode.removeChild(host);
      if (prevOverflow) {
        try {
          document.documentElement.style.overflow = prevOverflow.h;
          document.body.style.overflow = prevOverflow.b;
        } catch (e) { /* ignore */ }
        prevOverflow = null;
      }
    }

    function schedule() {
      if (timer) { clearTimeout(timer); timer = null; }
      var delay = current ? 15000 : 60000;
      timer = setTimeout(function () { poll(false); }, delay);
    }

    function apply(data) {
      current = activeFor(data);
      if (current) show();
      else hide();
      schedule();
    }

    function request(cb) {
      if (inflight) return;
      inflight = true;
      var done = false;
      function finish(ok, data) {
        if (done) return;
        done = true;
        inflight = false;
        lastFetch = Date.now();
        try { cb(ok, data); } catch (e) { /* ignore */ }
      }
      try {
        var x = new XMLHttpRequest();
        x.open('GET', API_URL + (API_URL.indexOf('?') >= 0 ? '&' : '?') + '_=' + Date.now(), true);
        x.timeout = 3000;
        x.onreadystatechange = function () {
          if (x.readyState !== 4) return;
          if (x.status >= 200 && x.status < 300) {
            var d = null;
            try { d = JSON.parse(x.responseText); } catch (e) { d = null; }
            if (d && d.ok === true) finish(true, d);
            else finish(false, null);
          } else finish(false, null);
        };
        x.ontimeout = function () { finish(false, null); };
        x.onerror = function () { finish(false, null); };
        x.onabort = function () { finish(false, null); };
        x.send();
      } catch (e) { finish(false, null); }
    }

    function poll(force) {
      if (inflight) return;
      if (!force && document.hidden) { schedule(); return; }
      request(function (ok, data) {
        if (ok) apply(data);
        else schedule(); // fail-open: keep the page as it is
      });
    }

    try {
      document.addEventListener('visibilitychange', function () {
        if (!document.hidden && Date.now() - lastFetch > 10000) poll(true);
      });
    } catch (e) { /* ignore */ }
    try {
      if (window.MutationObserver) {
        new MutationObserver(function () { if (current && els) render(); })
          .observe(document.documentElement, { attributes: true, attributeFilter: ['lang'] });
      }
    } catch (e) { /* ignore */ }
    window.__ocMaintRefresh = function () { poll(true); };

    function start() { poll(true); }
    if (document.readyState === 'loading') document.addEventListener('DOMContentLoaded', start);
    else start();
  } catch (e) {
    /* fail-open: never break the host page */
  }
})();
