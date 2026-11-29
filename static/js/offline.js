/* Offline-safe forms: a form marked data-offline that is submitted without a connection is kept on the device
   and sent when the connection returns. Values only (no files); nothing is sent until the browser is online again. */
(function () {
  var KEY = 'banan-offline-queue', T = window.OFFLINE_I18N || {};
  function load() { try { return JSON.parse(localStorage.getItem(KEY) || '[]'); } catch (e) { return []; } }
  function save(q) { localStorage.setItem(KEY, JSON.stringify(q)); badge(q.length); }
  function csrf() { var m = document.cookie.match(/(?:^|; )csrftoken=([^;]+)/); return m ? decodeURIComponent(m[1]) : ''; }
  function toast(msg) {
    var t = document.createElement('div'); t.className = 'offline-toast'; t.setAttribute('role', 'status'); t.textContent = msg;
    document.body.appendChild(t); setTimeout(function () { t.classList.add('out'); setTimeout(function () { t.remove(); }, 400); }, 4200);
  }
  function badge(n) {
    var b = document.getElementById('offlineBadge');
    if (!n) { if (b) b.remove(); return; }
    if (!b) { b = document.createElement('button'); b.id = 'offlineBadge'; b.type = 'button'; b.addEventListener('click', flush); document.body.appendChild(b); }
    b.textContent = (T.pending || 'Waiting to send') + ': ' + n;
  }
  document.addEventListener('submit', function (e) {
    var f = e.target;
    if (!f.matches || !f.matches('form[data-offline]') || navigator.onLine) return;
    e.preventDefault();
    var data = []; new FormData(f).forEach(function (v, k) { if (typeof v === 'string') data.push([k, v]); });
    var q = load(); q.push({ url: f.getAttribute('action') || location.pathname, data: data, at: Date.now() }); save(q);
    toast(T.saved || 'Saved on this device; it will be sent when you are back online.');
    f.reset();
  }, true);
  var busy = false;
  function flush() {
    if (busy || !navigator.onLine) return;
    var q = load(); if (!q.length) return;
    busy = true; var sent = 0;
    (function next() {
      var item = q[0];
      if (!item) { busy = false; save(q); if (sent) toast((T.sent || 'Sent') + ': ' + sent); return; }
      fetch(item.url, { method: 'POST', body: new URLSearchParams(item.data), credentials: 'same-origin', headers: { 'X-CSRFToken': csrf() } })
        .then(function (r) { if (!r.ok || /\/login\//.test(r.url)) throw new Error('rejected'); q.shift(); sent++; save(q); next(); })
        .catch(function () { busy = false; save(q); toast(T.failed || 'Could not send yet; will retry.'); });
    })();
  }
  window.addEventListener('online', flush);
  badge(load().length); if (navigator.onLine) setTimeout(flush, 1500);
  // keep customer data out of the page cache once the user signs out
  document.addEventListener('submit', function (e) {
    if (e.target.matches && e.target.matches('.logout-form') && navigator.serviceWorker && navigator.serviceWorker.controller)
      navigator.serviceWorker.controller.postMessage({ type: 'clear' });
  });
  if ('serviceWorker' in navigator) window.addEventListener('load', function () { navigator.serviceWorker.register('/sw.js').catch(function () {}); });
})();
