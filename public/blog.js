/* OpenCard Blog — shared client script (no external dependencies) */
(function () {
  "use strict";

  var LANG_KEY = "oc_blog_lang";

  function readStoredLang() {
    try {
      var v = localStorage.getItem(LANG_KEY);
      if (v === "ko" || v === "en") return v;
    } catch (e) {}
    return null;
  }

  function storeLang(lang) {
    if (lang !== "ko" && lang !== "en") return;
    try {
      localStorage.setItem(LANG_KEY, lang);
    } catch (e) {}
  }

  /**
   * detectLang() — system/browser language detection with explicit overrides.
   * Priority: ?lang=ko|en  →  localStorage (last toggle)  →  navigator.languages/language
   * Returns "ko" or "en". Korean systems get "ko"; everything else defaults to "en".
   */
  function detectLang() {
    try {
      var q = new URLSearchParams(window.location.search).get("lang");
      if (q === "ko" || q === "en") {
        storeLang(q);
        return q;
      }
    } catch (e) {}
    var saved = readStoredLang();
    if (saved) return saved;
    var langs = [];
    try {
      if (navigator.languages && navigator.languages.length) langs = Array.prototype.slice.call(navigator.languages);
      else if (navigator.language) langs = [navigator.language];
    } catch (e) {}
    for (var i = 0; i < langs.length; i++) {
      if (String(langs[i]).toLowerCase().indexOf("ko") === 0) return "ko";
    }
    return "en";
  }

  window.detectLang = detectLang;
  window.ocBlog = { detectLang: detectLang, storeLang: storeLang };

  function $(sel, root) {
    return (root || document).querySelector(sel);
  }
  function $$(sel, root) {
    return Array.prototype.slice.call((root || document).querySelectorAll(sel));
  }

  function pageLang() {
    return document.documentElement.dataset.lang || document.body.dataset.lang || "ko";
  }

  /* ---------- language links on click ---------- */
  function bindLangSwitch() {
    $$(".lang-switch a, .lang-switch button").forEach(function (el) {
      el.addEventListener("click", function () {
        var l = el.dataset.lang;
        if (l === "ko" || l === "en") storeLang(l);
      });
    });
  }

  /* ---------- bilingual inline pages (terms / privacy / 404) ---------- */
  function applyBilingual(lang) {
    document.documentElement.lang = lang;
    $$("[data-lang-block]").forEach(function (block) {
      block.classList.toggle("hidden", block.dataset.langBlock !== lang);
    });
    $$(".lang-switch a, .lang-switch button").forEach(function (el) {
      var on = el.dataset.lang === lang;
      if (el.tagName === "A") {
        if (on) el.setAttribute("aria-current", "true");
        else el.removeAttribute("aria-current");
      } else {
        el.setAttribute("aria-pressed", on ? "true" : "false");
      }
    });
    var ko = document.body.dataset.titleKo;
    var en = document.body.dataset.titleEn;
    if (ko && en) document.title = lang === "en" ? en : ko;
  }

  /* ---------- toast ---------- */
  var toastTimer = null;
  function showToast(message) {
    var toast = $("#toast");
    if (!toast) return;
    toast.textContent = message;
    toast.classList.add("show");
    if (toastTimer) clearTimeout(toastTimer);
    toastTimer = setTimeout(function () {
      toast.classList.remove("show");
    }, 2200);
  }

  /* ---------- copy link ---------- */
  function copyText(text) {
    if (navigator.clipboard && window.isSecureContext) {
      return navigator.clipboard.writeText(text).then(
        function () { return true; },
        function () { return legacyCopy(text); }
      );
    }
    return Promise.resolve(legacyCopy(text));
  }

  function legacyCopy(text) {
    try {
      var ta = document.createElement("textarea");
      ta.value = text;
      ta.setAttribute("readonly", "");
      ta.style.position = "fixed";
      ta.style.left = "-9999px";
      ta.style.top = "0";
      document.body.appendChild(ta);
      ta.select();
      var ok = document.execCommand("copy");
      document.body.removeChild(ta);
      return ok;
    } catch (e) {
      return false;
    }
  }

  function canonicalUrl() {
    var link = $('link[rel="canonical"]');
    return link && link.href ? link.href : window.location.href.split("?")[0];
  }

  /* ---------- home: search + category/tag filters ---------- */
  function initHome() {
    var grid = $("#postGrid");
    if (!grid) return;
    var cards = $$(".post-card", grid);
    var input = $("#searchInput");
    var clearBtn = $("#clearSearch");
    var catWrap = $("#categoryChips");
    var tagWrap = $("#tagChips");
    var countEl = $("#resultCount");
    var emptyEl = $("#emptyState");
    var resetBtn = $("#resetFilters");
    var emptyReset = $("#emptyReset");
    var lang = pageLang();
    var total = cards.length;
    var state = { q: "", category: "", tag: "" };

    try {
      var params = new URLSearchParams(window.location.search);
      state.q = params.get("q") || "";
      state.category = params.get("category") || "";
      state.tag = params.get("tag") || "";
    } catch (e) {}

    if (input) input.value = state.q;

    function syncControls() {
      if (catWrap) {
        $$(".chip", catWrap).forEach(function (c) {
          c.setAttribute("aria-pressed", (c.dataset.cat || "") === state.category ? "true" : "false");
        });
      }
      if (tagWrap) {
        $$(".chip", tagWrap).forEach(function (c) {
          c.setAttribute("aria-pressed", (c.dataset.tag || "") === state.tag ? "true" : "false");
        });
      }
      if (clearBtn) clearBtn.classList.toggle("hidden", !state.q);
      var active = !!(state.q || state.category || state.tag);
      if (resetBtn) resetBtn.classList.toggle("hidden", !active);
      if (resetBtn) resetBtn.hidden = !active;
    }

    function applyFilters() {
      var q = state.q.trim().toLowerCase();
      var terms = q ? q.split(/\s+/) : [];
      var visible = 0;
      cards.forEach(function (card) {
        var ok = true;
        if (state.category && card.dataset.category !== state.category) ok = false;
        if (ok && state.tag) {
          var tags = (card.dataset.tags || "").split("|");
          if (tags.indexOf(state.tag) === -1) ok = false;
        }
        if (ok && terms.length) {
          var hay = card.dataset.search || "";
          for (var i = 0; i < terms.length; i++) {
            if (hay.indexOf(terms[i]) === -1) { ok = false; break; }
          }
        }
        card.classList.toggle("is-hidden", !ok);
        if (ok) visible++;
      });

      if (emptyEl) emptyEl.classList.toggle("hidden", visible !== 0);
      if (grid) grid.classList.toggle("hidden", visible === 0);
      if (countEl) {
        if (lang === "ko") {
          countEl.textContent = visible === total ? total + "개의 글" : visible + " / " + total + "개의 글";
        } else {
          countEl.textContent = visible === total ? total + " posts" : visible + " / " + total + " posts";
        }
      }

      // keep filters shareable in the URL (preserve unrelated params such as ?lang=)
      try {
        var p = new URLSearchParams(window.location.search);
        p.delete("q");
        p.delete("category");
        p.delete("tag");
        if (state.q.trim()) p.set("q", state.q.trim());
        if (state.category) p.set("category", state.category);
        if (state.tag) p.set("tag", state.tag);
        var qs = p.toString();
        var next = window.location.pathname + (qs ? "?" + qs : "") + (window.location.hash || "");
        window.history.replaceState(null, "", next);
      } catch (e) {}

      syncControls();
    }

    function resetAll() {
      state.q = "";
      state.category = "";
      state.tag = "";
      if (input) input.value = "";
      applyFilters();
      if (input) input.focus({ preventScroll: true });
    }

    if (catWrap) {
      catWrap.addEventListener("click", function (ev) {
        var chip = ev.target.closest ? ev.target.closest(".chip") : null;
        if (!chip || !catWrap.contains(chip)) return;
        state.category = chip.dataset.cat || "";
        applyFilters();
      });
    }
    if (tagWrap) {
      tagWrap.addEventListener("click", function (ev) {
        var chip = ev.target.closest ? ev.target.closest(".chip") : null;
        if (!chip || !tagWrap.contains(chip)) return;
        var t = chip.dataset.tag || "";
        state.tag = state.tag === t ? "" : t;
        applyFilters();
      });
    }
    // tags shown on cards act as shortcut filters on the home page
    grid.addEventListener("click", function (ev) {
      var a = ev.target.closest ? ev.target.closest("a[data-card-tag]") : null;
      if (!a) return;
      ev.preventDefault();
      state.tag = a.dataset.cardTag || "";
      applyFilters();
      var posts = $("#posts");
      if (posts) {
        var y = posts.getBoundingClientRect().top + window.scrollY - 78;
        window.scrollTo({ top: Math.max(0, y), behavior: "smooth" });
      }
    });

    if (input) {
      input.addEventListener("input", function () {
        state.q = input.value;
        applyFilters();
      });
    }
    if (clearBtn) {
      clearBtn.addEventListener("click", function () {
        state.q = "";
        if (input) { input.value = ""; input.focus(); }
        applyFilters();
      });
    }
    if (resetBtn) resetBtn.addEventListener("click", resetAll);
    if (emptyReset) emptyReset.addEventListener("click", resetAll);

    document.addEventListener("keydown", function (ev) {
      var tag = (ev.target && ev.target.tagName) || "";
      var typing = tag === "INPUT" || tag === "TEXTAREA" || tag === "SELECT" || (ev.target && ev.target.isContentEditable);
      if (ev.key === "/" && !typing && !ev.ctrlKey && !ev.metaKey && !ev.altKey && input) {
        ev.preventDefault();
        input.focus();
      } else if (ev.key === "Escape" && ev.target === input) {
        if (input.value) {
          state.q = "";
          input.value = "";
          applyFilters();
        } else {
          input.blur();
        }
      }
    });

    applyFilters();
  }

  /* ---------- post: reading progress, TOC highlight, share ---------- */
  function initPost() {
    var body = $("#articleBody");
    if (!body) return;

    // Reading progress bar
    var bar = $("#readProgress");
    function updateProgress() {
      if (!bar) return;
      var doc = document.documentElement;
      var scrollTop = window.pageYOffset || doc.scrollTop || 0;
      var max = (doc.scrollHeight || 0) - window.innerHeight;
      var ratio = max > 0 ? Math.min(1, Math.max(0, scrollTop / max)) : 0;
      bar.style.transform = "scaleX(" + ratio.toFixed(4) + ")";
    }
    var ticking = false;
    function onScroll() {
      if (ticking) return;
      ticking = true;
      window.requestAnimationFrame(function () {
        ticking = false;
        updateProgress();
        highlightToc();
      });
    }
    window.addEventListener("scroll", onScroll, { passive: true });
    window.addEventListener("resize", onScroll);

    // TOC active link
    var tocLinks = $$(".toc-link");
    var headings = tocLinks
      .map(function (a) {
        var id = a.getAttribute("href").slice(1);
        var el = document.getElementById(id);
        return el ? { id: id, el: el, link: a } : null;
      })
      .filter(Boolean);

    function highlightToc() {
      if (!headings.length) return;
      var pos = 120;
      var current = headings[0];
      for (var i = 0; i < headings.length; i++) {
        var top = headings[i].el.getBoundingClientRect().top;
        if (top <= pos) current = headings[i];
        else break;
      }
      var nearBottom = window.innerHeight + window.pageYOffset >= document.documentElement.scrollHeight - 4;
      if (nearBottom) current = headings[headings.length - 1];
      headings.forEach(function (h) {
        var on = h === current;
        h.link.classList.toggle("active", on);
        if (on) h.link.setAttribute("aria-current", "location");
        else h.link.removeAttribute("aria-current");
      });
    }

    // Share buttons
    $$(".js-copy-link").forEach(function (btn) {
      btn.addEventListener("click", function () {
        var url = canonicalUrl();
        var label = btn.querySelector(".js-copy-label");
        var original = label ? label.textContent : "";
        copyText(url).then(function (ok) {
          if (ok) {
            showToast(btn.dataset.copiedToast || "링크가 복사되었습니다");
            if (label) {
              label.textContent = btn.dataset.copiedLabel || "복사됨!";
              setTimeout(function () { label.textContent = original; }, 1800);
            }
          } else {
            showToast(btn.dataset.copyFailToast || "주소창의 링크를 복사해 주세요");
          }
        });
      });
    });

    $$(".js-native-share").forEach(function (btn) {
      if (navigator.share) {
        btn.classList.remove("hidden");
        btn.addEventListener("click", function () {
          navigator.share({
            title: document.title,
            text: ($('meta[name="description"]') || {}).content || "",
            url: canonicalUrl()
          }).catch(function () {});
        });
      }
    });

    $$("a[data-share-net]").forEach(function (a) {
      a.addEventListener("click", function () {
        var net = a.dataset.shareNet;
        var url = canonicalUrl();
        var title = a.dataset.shareTitle || document.title;
        if (net === "x") {
          a.href = "https://twitter.com/intent/tweet?text=" + encodeURIComponent(title) + "&url=" + encodeURIComponent(url);
        } else if (net === "facebook") {
          a.href = "https://www.facebook.com/sharer/sharer.php?u=" + encodeURIComponent(url);
        }
      });
    });

    updateProgress();
    highlightToc();
  }

  /* ---------- boot ---------- */
  function init() {
    bindLangSwitch();

    var bilingual = document.body && document.body.dataset.bilingual === "1";
    if (bilingual) {
      applyBilingual(detectLang());
    } else {
      var q = null;
      try { q = new URLSearchParams(window.location.search).get("lang"); } catch (e) {}
      if (q === "ko" || q === "en") storeLang(q);
      var page = pageLang();
      var alt = document.documentElement.dataset.altUrl;
      if (alt && !q && page === "ko" && detectLang() === "en") {
        // Korean (/ and /posts/...) is the default URL space and follows system/browser
        // language detection (navigator.languages) plus the saved KO/EN choice.
        // Explicit English URLs (/en/...) are always respected as-is.
        var search = window.location.search || "";
        var hash = window.location.hash || "";
        window.location.replace(alt + search + hash);
        return;
      }
    }

    var page = document.body && document.body.dataset.page;
    if (page === "home") initHome();
    if (page === "post") initPost();
  }

  if (document.readyState === "loading") {
    document.addEventListener("DOMContentLoaded", init);
  } else {
    init();
  }
})();
