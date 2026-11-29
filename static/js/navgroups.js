/* Side-menu groups: the group holding the current page is open (server-rendered); the others remember what the user chose. */
(function () {
  var KEY = 'banan-nav-groups', saved = {};
  try { saved = JSON.parse(localStorage.getItem(KEY) || '{}'); } catch (e) {}
  function set(g, open) { g.classList.toggle('open', open); var b = g.querySelector('.ngh'); if (b) b.setAttribute('aria-expanded', open ? 'true' : 'false'); }
  document.querySelectorAll('.ngrp').forEach(function (g) {
    var open = g.classList.contains('open') || !!g.querySelector('.nav.on') || saved[g.dataset.group] === true;
    set(g, open);
    g.classList.toggle('has-active', !!g.querySelector('.nav.on'));
  });
  document.addEventListener('click', function (e) {
    var h = e.target.closest && e.target.closest('.ngh');
    if (!h) return;
    var g = h.parentNode, open = !g.classList.contains('open');
    set(g, open); saved[g.dataset.group] = open;
    try { localStorage.setItem(KEY, JSON.stringify(saved)); } catch (err) {}
  });
})();

/* Compact-rail tooltips: one floating label placed beside the hovered icon (the rail itself scrolls, so a CSS pseudo-element would be clipped). */
(function () {
  var tip = document.createElement('div'); tip.id = 'navtip'; tip.setAttribute('role', 'tooltip'); document.body.appendChild(tip);
  function rail() { return window.matchMedia('(min-width:992px)').matches && !document.documentElement.classList.contains('side-pinned'); }
  function hide() { tip.classList.remove('on'); }
  document.addEventListener('mouseover', function (e) {
    var a = e.target.closest && e.target.closest('.side .nav[data-tip]');
    if (!a || !rail()) return hide();
    tip.textContent = a.dataset.tip;
    var r = a.getBoundingClientRect(), w = tip.offsetWidth, h = tip.offsetHeight, rtl = document.documentElement.dir === 'rtl';
    tip.style.top = Math.max(6, r.top + r.height / 2 - h / 2) + 'px';
    tip.style.left = (rtl ? Math.max(6, r.left - 14 - w) : r.right + 14) + 'px';
    tip.classList.add('on');
  });
  document.addEventListener('mouseout', function (e) { if (e.target.closest && e.target.closest('.side .nav[data-tip]')) hide(); });
  var rl = document.querySelector('.side .rail'); if (rl) rl.addEventListener('scroll', hide, { passive: true });
  window.addEventListener('resize', hide);
})();

/* Compact rail: a group icon opens its links in a flyout beside the rail. The links are moved to <body> while it is open
   (the rail scrolls and has a blurred background, either would clip or re-anchor a fixed panel) and put back on close. */
(function () {
  var fly = null, timer = null;
  function rail() { return window.matchMedia('(min-width:992px)').matches && !document.documentElement.classList.contains('side-pinned'); }
  function close() {
    clearTimeout(timer);
    if (!fly) return;
    fly.ngb.classList.remove('ngfly'); fly.ngb.removeAttribute('style');
    fly.g.appendChild(fly.ngb); fly.g.classList.remove('fly'); fly = null;
  }
  function open(g) {
    if (fly && fly.g === g) return;
    close();
    var ngb = g.querySelector('.ngb'), h = g.querySelector('.ngh');
    if (!ngb || !h) return;
    var r = h.getBoundingClientRect(), rtl = document.documentElement.dir === 'rtl';
    ngb.classList.add('ngfly'); document.body.appendChild(ngb);
    var w = ngb.offsetWidth, hh = ngb.offsetHeight;
    ngb.style.setProperty('--fly-from', rtl ? '-8px' : '8px');
    ngb.style.top = Math.min(Math.max(8, r.top), Math.max(8, innerHeight - hh - 8)) + 'px';
    ngb.style.left = (rtl ? Math.max(8, r.left - 10 - w) : r.right + 10) + 'px';
    g.classList.add('fly'); fly = { g: g, ngb: ngb };
    var tip = document.getElementById('navtip'); if (tip) tip.classList.remove('on');
  }
  document.addEventListener('click', function (e) {
    if (!rail()) return close();
    var h = e.target.closest && e.target.closest('.ngh');
    if (h) { e.stopImmediatePropagation(); var g = h.parentNode; return fly && fly.g === g ? close() : open(g); }
    if (!(e.target.closest && e.target.closest('.ngfly'))) close();
  }, true);                       // capture: runs before the accordion handler above
  document.addEventListener('mouseover', function (e) {
    if (!rail() || !window.matchMedia('(hover:hover)').matches) return;
    var h = e.target.closest && e.target.closest('.ngh');
    if (h) { clearTimeout(timer); open(h.parentNode); } else if (e.target.closest && e.target.closest('.ngfly')) clearTimeout(timer);
  });
  document.addEventListener('mouseout', function (e) {
    if (!fly || !rail()) return;
    var to = e.relatedTarget;
    if (to && to.closest && (to.closest('.ngfly') || to.closest('.ngh'))) return;
    clearTimeout(timer); timer = setTimeout(close, 280);
  });
  document.addEventListener('keydown', function (e) { if (e.key === 'Escape') close(); });
  window.addEventListener('resize', close);
  var rl = document.querySelector('.side .rail'); if (rl) rl.addEventListener('scroll', close, { passive: true });
  document.addEventListener('click', function (e) { if (e.target.closest && e.target.closest('[data-side-toggle]')) close(); });
})();
