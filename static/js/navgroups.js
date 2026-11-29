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
