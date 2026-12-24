/* 생활콕 공통 스크립트 — 외부 의존성 없음(바닐라 JS).
   1) 사이트 내 검색 모달(/search-index.json 1회 지연 로드)
   2) 본문 목차(TOC) 현재 위치 하이라이트
   3) 읽기 진행률 바 · 맨 위로 버튼
   4) 글 공유(Web Share API) · 링크 복사
*/
(function () {
  'use strict';
  var doc = document;

  function onReady(fn) {
    if (doc.readyState === 'loading') doc.addEventListener('DOMContentLoaded', fn);
    else fn();
  }

  /* ── 1) 사이트 내 검색 ─────────────────────────────────── */
  function initSearch() {
    var modal = doc.getElementById('search-modal');
    if (!modal) return;
    var input = doc.getElementById('search-input');
    var list = doc.getElementById('search-results');
    var index = null;
    var loading = false;
    var lastFocus = null;

    function open() {
      lastFocus = doc.activeElement;
      modal.hidden = false;
      doc.body.classList.add('search-open');
      if (!index && !loading) loadIndex();
      else if (index) render(input.value);
      window.setTimeout(function () { if (input) input.focus(); }, 20);
    }
    function close() {
      modal.hidden = true;
      doc.body.classList.remove('search-open');
      if (lastFocus && typeof lastFocus.focus === 'function') lastFocus.focus();
    }
    function loadIndex() {
      loading = true;
      if (list) list.innerHTML = '<li><p class="search-empty">검색 목록을 불러오는 중입니다…</p></li>';
      fetch('/search-index.json', { credentials: 'same-origin' })
        .then(function (r) { if (!r.ok) throw new Error('HTTP ' + r.status); return r.json(); })
        .then(function (data) {
          index = (data && data.items) || [];
          loading = false;
          render(input ? input.value : '');
        })
        .catch(function () {
          loading = false;
          if (list) list.innerHTML = '<li><p class="search-empty">검색 목록을 불러오지 못했습니다. 잠시 후 다시 시도해 주세요.</p></li>';
        });
    }
    function norm(s) { return String(s || '').toLowerCase().replace(/\s+/g, ' ').trim(); }
    function score(item, words, q) {
      var t = norm(item.t), d = norm(item.d), k = norm(item.k), c = norm(item.c);
      var hay = t + ' ' + d + ' ' + k + ' ' + c;
      var s = 0;
      for (var i = 0; i < words.length; i++) {
        if (hay.indexOf(words[i]) === -1) return 0;
        if (t.indexOf(words[i]) !== -1) s += 8;
        if (c.indexOf(words[i]) !== -1) s += 3;
        if (k.indexOf(words[i]) !== -1) s += 2;
        if (d.indexOf(words[i]) !== -1) s += 1;
      }
      if (t === q) s += 20;
      if (t.indexOf(q) !== -1) s += 6;
      return s;
    }
    function render(raw) {
      if (!list) return;
      var q = norm(raw);
      list.innerHTML = '';
      if (!index) return;
      var items;
      if (!q) {
        // 빈 검색어: 무료 도구부터 추천
        items = index.filter(function (it) { return it.c === '무료 도구'; }).slice(0, 6);
        if (!items.length) items = index.slice(0, 6);
      } else {
        var words = q.split(' ').filter(Boolean);
        var scored = index.map(function (it) { return { it: it, s: score(it, words, q) }; })
          .filter(function (x) { return x.s > 0; })
          .sort(function (a, b) { return b.s - a.s; });
        items = scored.slice(0, 10).map(function (x) { return x.it; });
      }
      if (!items.length) {
        var p = doc.createElement('p');
        p.className = 'search-empty';
        p.textContent = '“‘' + raw.trim() + '’에 맞는 글을 찾지 못했습니다. 다른 검색어로 찾아보세요.';
        list.appendChild(p);
        return;
      }
      items.forEach(function (it) {
        var li = doc.createElement('li');
        var a = doc.createElement('a');
        a.href = it.u;
        var t = doc.createElement('span'); t.className = 'search-result-title'; t.textContent = it.t;
        var m = doc.createElement('span'); m.className = 'search-result-meta'; m.textContent = it.c || '';
        var d = doc.createElement('span'); d.className = 'search-result-desc'; d.textContent = it.d || '';
        a.appendChild(t); a.appendChild(m); a.appendChild(d);
        li.appendChild(a);
        list.appendChild(li);
      });
    }
    if (input) {
      input.addEventListener('input', function () { render(input.value); });
      input.addEventListener('keydown', function (e) {
        if (e.key === 'Enter') {
          var first = list && list.querySelector('a');
          if (first) { e.preventDefault(); window.location.href = first.getAttribute('href'); }
        }
      });
    }
    doc.addEventListener('click', function (e) {
      var t = e.target.closest ? e.target.closest('[data-search-open]') : null;
      if (t) { e.preventDefault(); open(); return; }
      if (e.target.closest && e.target.closest('[data-search-close]')) { e.preventDefault(); close(); }
    });
    doc.addEventListener('keydown', function (e) {
      if (e.key === 'Escape' && !modal.hidden) { close(); return; }
      var tag = (doc.activeElement && doc.activeElement.tagName) || '';
      var typing = /^(INPUT|TEXTAREA|SELECT)$/.test(tag) || (doc.activeElement && doc.activeElement.isContentEditable);
      if (modal.hidden && !typing && (e.key === '/' || ((e.ctrlKey || e.metaKey) && (e.key === 'k' || e.key === 'K')))) {
        e.preventDefault(); open();
      }
    });
  }

  /* ── 2) 목차 하이라이트 ───────────────────────────────── */
  function initToc() {
    var links = Array.prototype.slice.call(doc.querySelectorAll('.toc a[href^="#"]'));
    if (!links.length) return;
    var pairs = links.map(function (a) {
      var id = decodeURIComponent(a.getAttribute('href').slice(1));
      return { a: a, el: doc.getElementById(id) };
    }).filter(function (p) { return p.el; });
    if (!pairs.length) return;
    var current = null;
    function update() {
      var y = window.scrollY + 140;
      var found = null;
      for (var i = 0; i < pairs.length; i++) {
        if (pairs[i].el.getBoundingClientRect().top + window.scrollY <= y) found = pairs[i];
      }
      if (!found) found = pairs[0];
      if (found === current) return;
      if (current) current.a.parentNode.classList.remove('active');
      current = found;
      found.a.parentNode.classList.add('active');
    }
    var ticking = false;
    window.addEventListener('scroll', function () {
      if (ticking) return;
      ticking = true;
      window.requestAnimationFrame(function () { ticking = false; update(); });
    }, { passive: true });
    update();
  }

  /* ── 3) 읽기 진행률 · 맨 위로 ─────────────────────────── */
  function initScrollUi() {
    var bar = doc.querySelector('.read-progress');
    var top = doc.querySelector('[data-to-top]');
    var ticking = false;
    function update() {
      var docEl = doc.documentElement;
      var max = Math.max(1, docEl.scrollHeight - window.innerHeight);
      var pct = Math.min(100, Math.max(0, (window.scrollY / max) * 100));
      if (bar) bar.style.width = pct.toFixed(1) + '%';
      if (top) top.hidden = window.scrollY < 600;
    }
    window.addEventListener('scroll', function () {
      if (ticking) return;
      ticking = true;
      window.requestAnimationFrame(function () { ticking = false; update(); });
    }, { passive: true });
    window.addEventListener('resize', update);
    if (top) top.addEventListener('click', function () {
      window.scrollTo({ top: 0, behavior: 'smooth' });
    });
    update();
  }

  /* ── 4) 공유 · 링크 복사 ──────────────────────────────── */
  function flash(btn, text) {
    if (!btn) return;
    var old = btn.textContent;
    btn.textContent = text;
    window.setTimeout(function () { btn.textContent = old; }, 1800);
  }
  function copyLink(btn) {
    var url = window.location.href;
    if (navigator.clipboard && navigator.clipboard.writeText) {
      navigator.clipboard.writeText(url).then(function () { flash(btn, '복사됨 ✓'); },
        function () { flash(btn, '복사 실패'); });
    } else {
      var ta = doc.createElement('textarea');
      ta.value = url; ta.setAttribute('readonly', '');
      ta.style.position = 'absolute'; ta.style.left = '-9999px';
      doc.body.appendChild(ta); ta.select();
      try { doc.execCommand('copy'); flash(btn, '복사됨 ✓'); } catch (e) { flash(btn, '복사 실패'); }
      doc.body.removeChild(ta);
    }
  }
  function initShare() {
    var shareBtn = doc.querySelector('[data-share]');
    var copyBtn = doc.querySelector('[data-copy-link]');
    if (shareBtn) shareBtn.addEventListener('click', function () {
      var data = { title: doc.title, url: window.location.href };
      if (navigator.share) {
        navigator.share(data).catch(function () { /* 사용자가 취소한 경우 무시 */ });
      } else {
        copyLink(shareBtn);
      }
    });
    if (copyBtn) copyBtn.addEventListener('click', function () { copyLink(copyBtn); });
  }

  onReady(function () {
    initSearch();
    initToc();
    initScrollUi();
    initShare();
  });
})();
