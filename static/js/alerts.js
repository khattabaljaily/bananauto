/* The bell in the top bar: unread count, a small list of the latest alerts, mark all read, link to the full page. */
(function () {
  var box = document.getElementById('alm'); if (!box) return;
  var btn = document.getElementById('almBtn'), menu = document.getElementById('almMenu'), list = document.getElementById('almList');
  var badge = btn.querySelector('.alm-n');
  function esc(s) { var d = document.createElement('div'); d.textContent = s == null ? '' : s; return d.innerHTML; }
  function csrf() { var m = document.cookie.match(/(?:^|;\s*)csrftoken=([^;]+)/); var i = document.querySelector('[name=csrfmiddlewaretoken]'); return m ? m[1] : (i ? i.value : ''); }
  function setCount(n) { badge.textContent = n > 99 ? '99+' : n; badge.hidden = !n; }
  function load() {
    return fetch(box.dataset.api, { headers: { 'X-Requested-With': 'fetch' } }).then(function (r) { return r.json(); }).then(function (d) {
      setCount(d.unread);
      if (!d.items.length) { list.innerHTML = '<div class="alm-empty">' + esc(box.dataset.empty) + '</div>'; return; }
      list.innerHTML = d.items.map(function (a) {
        return '<a class="alm-item' + (a.read ? '' : ' unread') + '" href="' + box.dataset.open.replace('/0/', '/' + a.id + '/') + '">' +
          '<span class="alm-ic"><svg class="ico"><use href="#i-chat"/></svg></span><span class="alm-b"><b>' + esc(a.title) + '</b>' +
          (a.text ? '<span class="alm-t">' + esc(a.text) + '</span>' : '') + '<small dir="ltr">' + esc(a.time) + '</small></span>' +
          (a.read ? '' : '<i class="alm-dot"></i>') + '</a>';
      }).join('');
    }).catch(function () {});
  }
  function open(v) { menu.hidden = !v; btn.setAttribute('aria-expanded', v ? 'true' : 'false'); if (v) load(); }
  btn.addEventListener('click', function (e) { e.stopPropagation(); open(menu.hidden); });
  document.addEventListener('click', function (e) { if (!menu.hidden && !box.contains(e.target)) open(false); });
  document.addEventListener('keydown', function (e) { if (e.key === 'Escape' && !menu.hidden) { open(false); btn.focus(); } });
  document.getElementById('almAll').addEventListener('click', function () {
    var fd = new FormData(); fd.append('csrfmiddlewaretoken', csrf());
    fetch(box.dataset.readall, { method: 'POST', body: fd, headers: { 'X-Requested-With': 'fetch', 'X-CSRFToken': csrf() } }).then(load);
  });
  setInterval(function () { if (!document.hidden) load(); }, 30000);
  document.addEventListener('visibilitychange', function () { if (!document.hidden) load(); });
})();
