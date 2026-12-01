/* The work-order page: the diagnosis window, pricing its suggested lines, and deleting several quote lines at once. */
(function () {
  // ── windows ──
  function open(d) { if (d && !d.open) { d.showModal(); document.documentElement.classList.add('sheet-open'); } }
  document.querySelectorAll('dialog.sheet').forEach(function (d) {
    d.addEventListener('close', function () { document.documentElement.classList.remove('sheet-open'); });
    d.addEventListener('click', function (e) { if (e.target === d || e.target.closest('[data-close-dialog]')) d.close(); });
    if (d.hasAttribute('data-open-now')) {
      open(d);
      history.replaceState(null, '', location.pathname);        // a reload shows the page, not the window again
    }
  });
  document.addEventListener('click', function (e) {
    var b = e.target.closest('[data-open-dialog]');
    if (b) open(document.getElementById(b.dataset.openDialog));
  });

  // ── suggested lines: typing a price ticks the line; a ticked line cannot go without a price ──
  document.querySelectorAll('[data-suggest-form]').forEach(function (form) {
    var picks = Array.prototype.slice.call(form.querySelectorAll('input[name="pick"]'));
    var all = form.querySelector('[data-pick-all]');
    function priceOf(box) { return form.querySelector('[name="price_' + box.value + '"]'); }
    function sync() {
      picks.forEach(function (box) { priceOf(box).required = box.checked; });
      if (all) all.checked = picks.length > 0 && picks.every(function (b) { return b.checked; });
    }
    picks.forEach(function (box) {
      var price = priceOf(box), typed = false;
      box.addEventListener('change', sync);
      price.addEventListener('input', function () {
        if (price.value !== '') { box.checked = true; typed = true; } else if (typed) { box.checked = false; typed = false; }
        sync();
      });
    });
    if (all) all.addEventListener('change', function () { picks.forEach(function (b) { b.checked = all.checked; }); sync(); });
    form.addEventListener('submit', function (e) {
      if (picks.some(function (b) { return b.checked; })) return;
      e.preventDefault();
      BaDialog.alert(form.dataset.none);
    });
    if (!picks.length) form.querySelector('.sugbar').hidden = true;
    sync();
  });

  // ── several quote lines at once ──
  var bulk = document.getElementById('bulkdel');
  if (bulk) {
    var rows = Array.prototype.slice.call(document.querySelectorAll('input.rowpick'));
    var every = bulk.querySelector('[data-check-all]'), button = bulk.querySelector('[data-bulk-button]');
    var count = bulk.querySelector('[data-bulk-count]');
    var refresh = function () {
      var n = rows.filter(function (b) { return b.checked; }).length;
      button.disabled = !n;
      count.textContent = n ? '(' + n + ')' : '';
      every.checked = n === rows.length;
      every.indeterminate = n > 0 && n < rows.length;
      bulk.setAttribute('data-confirm', bulk.dataset.question.replace('{n}', n));
    };
    rows.forEach(function (b) { b.addEventListener('change', refresh); });
    every.addEventListener('change', function () { rows.forEach(function (b) { b.checked = every.checked; }); refresh(); });
    refresh();
  }

  document.querySelectorAll('[data-autosubmit-select]').forEach(function (s) {
    s.addEventListener('change', function () { s.form.requestSubmit(); });
  });
})();
