/* BananAuto dialogs. House rule: the browser's own pop-ups never appear anywhere (confirm / alert / prompt boxes and the
   bubbles on form fields). Everything goes through this window.
   - A form that needs a "are you sure?":  <form data-confirm="question" data-confirm-title="…" data-confirm-ok="…" data-danger>
   - A message from script:                BaDialog.alert('text')
   - Invalid fields (required, min, …) are listed in the same window and marked on the page. */
var BaDialog = (function () {
  var T = window.BA_DLG || {};
  var ICONS = { ask: '#i-check', danger: '#i-alert', info: '#i-alert' };

  function el(tag, cls, text) {
    var n = document.createElement(tag);
    if (cls) n.className = cls;
    if (text) n.textContent = text;
    return n;
  }

  function open(o) {
    var d = el('dialog', 'bam' + (o.tone === 'danger' ? ' danger' : ''));
    var box = el('div', 'bam-box');
    var icon = el('div', 'bam-ic');
    icon.innerHTML = '<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2.2" stroke-linecap="round" stroke-linejoin="round">' +
      (o.tone === 'danger' ? '<path d="M4 7h16M9 7V4h6v3M6 7l1 13h10l1-13M10 11v6M14 11v6"/>' :
        o.tone === 'info' ? '<circle cx="12" cy="12" r="9"/><path d="M12 8v5M12 16.5v.01"/>' :
          '<circle cx="12" cy="12" r="9"/><path d="M9.2 9.3a2.9 2.9 0 0 1 5.6 1c0 1.9-2.8 2.4-2.8 4M12 17.5v.01"/>') + '</svg>';
    var title = el('h3', '', o.title);
    title.id = 'bam-title';
    d.setAttribute('aria-labelledby', title.id);
    box.appendChild(icon); box.appendChild(title);
    if (o.text) box.appendChild(el('p', '', o.text));
    if (o.list) {
      var ul = el('ul');
      o.list.forEach(function (row) {
        var li = el('li');
        li.appendChild(el('b', '', row[0])); li.appendChild(el('span', '', row[1]));
        ul.appendChild(li);
      });
      box.appendChild(ul);
    }
    var bar = el('div', 'bam-bar');
    var done = false;
    function close(answer) {
      if (done) return;
      done = true;
      d.close(); d.remove();
      if (o.then) o.then(answer);
    }
    var ok = el('button', 'bam-ok', o.ok || T.ok || 'OK');
    ok.type = 'button';
    ok.addEventListener('click', function () { close(true); });
    bar.appendChild(ok);
    var cancel = null;
    if (o.cancel) {
      cancel = el('button', 'bam-no', o.cancel);
      cancel.type = 'button';
      cancel.addEventListener('click', function () { close(false); });
      bar.appendChild(cancel);
    }
    box.appendChild(bar); d.appendChild(box);
    d.addEventListener('cancel', function (e) { e.preventDefault(); close(false); });       // Esc
    d.addEventListener('click', function (e) { if (e.target === d) close(false); });       // tap outside
    document.body.appendChild(d);
    d.showModal();
    (cancel || ok).focus();                                                               // Enter never confirms by accident
  }

  // ── confirmations: runs before every other submit listener, so nothing is sent until "yes" ──
  window.addEventListener('submit', function (e) {
    var f = e.target;
    if (!f.hasAttribute || !f.hasAttribute('data-confirm')) return;
    if (f._confirmed) return;
    e.preventDefault(); e.stopImmediatePropagation();
    var submitter = e.submitter, danger = f.hasAttribute('data-danger');
    open({
      tone: danger ? 'danger' : 'ask', title: f.dataset.confirmTitle || T.sure, text: f.dataset.confirm,
      ok: f.dataset.confirmOk || T.ok, cancel: T.back,
      then: function (yes) {
        if (!yes) return;
        f._confirmed = true;
        f.requestSubmit(submitter || undefined);
        f._confirmed = false;
      }
    });
  }, true);

  // ── invalid fields: no browser bubble; one window that names them ──
  var bad = [];
  function labelOf(i) {
    var l = (i.labels && i.labels[0]) || null;
    if (!l) { var wrap = i.closest('.fld,.af,p,td'); l = wrap && wrap.querySelector('label'); }
    var text = (l && l.textContent) || i.getAttribute('aria-label') || (i.closest('td') || i).getAttribute('data-label') || i.placeholder || T.field;
    return text.replace(/\s+/g, ' ').replace(/[:：*]\s*$/, '').trim();
  }
  function whyNot(i) {
    var v = i.validity;
    if (v.valueMissing) return T.required;
    if (v.rangeUnderflow) return (T.min || '').replace('%s', i.min);
    if (v.rangeOverflow) return (T.max || '').replace('%s', i.max);
    if (v.tooShort) return (T.short || '').replace('%s', i.minLength);
    if (v.typeMismatch && i.type === 'email') return T.email;
    return T.invalid;
  }
  document.addEventListener('invalid', function (e) {
    e.preventDefault();
    var i = e.target;
    if (!bad.length) setTimeout(report, 0);                     // the browser fires one event per field: gather them all
    bad.push(i);
    i.classList.add('bam-bad');
    i.addEventListener('input', function () { i.classList.remove('bam-bad'); }, { once: true });
    i.addEventListener('change', function () { i.classList.remove('bam-bad'); }, { once: true });
  }, true);
  function report() {
    var fields = bad; bad = [];
    var seen = {}, rows = [];
    fields.forEach(function (i) {
      var key = i.name || labelOf(i);
      if (!seen[key]) { seen[key] = 1; rows.push([labelOf(i), whyNot(i)]); }
    });
    open({
      tone: 'info', title: T.check, list: rows.slice(0, 6), ok: T.fix,
      then: function () {
        var first = fields[0];
        first.scrollIntoView({ block: 'center', behavior: 'smooth' });
        first.focus({ preventScroll: true });
      }
    });
  }

  function message(text, title) { open({ tone: 'info', title: title || T.note, text: String(text) }); }
  window.alert = function (text) { message(text); };            // a library that tries a browser box gets ours
  return { open: open, alert: message };
})();
