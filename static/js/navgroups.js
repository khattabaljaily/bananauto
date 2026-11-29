/* Side-menu groups: the group holding the current page is open (server-rendered); the others remember what the user chose. */
(function () {
  var KEY = 'banan-nav-groups', saved = {};
  try { saved = JSON.parse(localStorage.getItem(KEY) || '{}'); } catch (e) {}
  function set(g, open) { g.classList.toggle('open', open); var b = g.querySelector('.ngh'); if (b) b.setAttribute('aria-expanded', open ? 'true' : 'false'); }
  document.querySelectorAll('.ngrp').forEach(function (g) {
    var open = g.classList.contains('open') || !!g.querySelector('.nav.on') || saved[g.dataset.group] === true;
    set(g, open);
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
