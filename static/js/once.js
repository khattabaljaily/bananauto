/* Each form on a page gets one key. Sending the same form twice (Enter pressed twice, back and send again, a retry on a
   slow line) carries the same key, and the server carries it out once (apps/core/guard.py). */
(function () {
  function key() {
    if (window.crypto && crypto.randomUUID) return crypto.randomUUID();
    return Date.now().toString(36) + Math.random().toString(36).slice(2) + Math.random().toString(36).slice(2);
  }
  function stamp(form) {
    if ((form.getAttribute('method') || '').toLowerCase() !== 'post' || form.querySelector(':scope > input[name="_once"]')) return;
    var i = document.createElement('input');
    i.type = 'hidden'; i.name = '_once'; i.value = key();
    form.appendChild(i);
  }
  document.querySelectorAll('form').forEach(stamp);
  document.addEventListener('submit', function (e) { stamp(e.target); }, true);      // forms added after load
})();
