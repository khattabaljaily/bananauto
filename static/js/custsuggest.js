/* «Is this customer already registered?» While a name, phone or QID is typed, matching customers are listed.
   <form data-cust-url="…" data-cust-mode="pick|link">
   pick (reception): choosing one fills the form, keeps the hidden customer_id and locks the fields;
   link (new customer): choosing one opens that customer's page, where the car is added. */
(function () {
  var form = document.querySelector('form[data-cust-url]');
  if (!form) return;
  var pick = form.dataset.custMode === 'pick';
  function field(key) { return form.querySelector('[data-cust="' + key + '"]') || (pick ? null : form.querySelector('[name="' + key + '"]')); }
  var inputs = { name: field('name'), phone: field('phone'), qid: field('qid') };
  var idBox = form.querySelector('[name="customer_id"]'), chosen = form.querySelector('[data-cust-chosen]'), cars = form.querySelector('[data-cust-cars]');
  var list = document.createElement('div');
  list.className = 'custlist'; list.hidden = true;
  var title = form.dataset.custTitle || '';
  var timer, turn = 0, autofilled = false;

  function el(tag, cls, text) { var n = document.createElement(tag); if (cls) n.className = cls; if (text) n.textContent = text; return n; }
  function hide() { list.hidden = true; list.textContent = ''; }

  function show(input, rows) {
    list.textContent = '';
    if (!rows.length) { hide(); return; }
    list.appendChild(el('div', 'custlist-h', title));
    rows.forEach(function (c) {
      var row = el(pick ? 'button' : 'a', 'custrow');
      if (pick) row.type = 'button'; else row.href = c.url;
      var top = el('span'); top.appendChild(el('b', '', c.name));
      var num = el('bdi', 'muted', c.phone + (c.qid ? ' · QID ' + c.qid : '')); num.dir = 'ltr'; top.appendChild(num);
      row.appendChild(top);
      if (c.vehicles.length) row.appendChild(el('small', 'muted', c.vehicles.map(function (v) { return v.plate + (v.car ? ' ' + v.car : ''); }).join(' ، ')));
      if (pick) row.addEventListener('click', function () { choose(c); hide(); });
      list.appendChild(row);
    });
    input.closest('[data-cust-box]') ? input.closest('[data-cust-box]').after(list) : input.parentNode.appendChild(list);
    list.hidden = false;
  }

  function choose(c) {
    idBox.value = c.id;
    inputs.name.value = c.name; inputs.phone.value = c.phone;
    inputs.name.readOnly = inputs.phone.readOnly = true;
    if (c.qid) { inputs.qid.value = c.qid; inputs.qid.readOnly = true; } else { inputs.qid.readOnly = false; }
    var lang = form.querySelector('[name="customer_language"]');
    if (lang && c.language) lang.value = c.language;
    chosen.hidden = false;
    var twin = form.querySelector('[data-cust-twin]'); if (twin) twin.hidden = true;
    cars.textContent = '';
    (c.vehicles || []).forEach(function (v) {   // the car may be one they already have: one tap fills its plate
      var b = el('button', 'carchip', v.plate + (v.car ? ' · ' + v.car : '')); b.type = 'button';
      b.addEventListener('click', function () {
        var plate = form.querySelector('[name="plate"]');
        plate.value = v.plate; plate.dispatchEvent(new Event('input', { bubbles: true }));
        plate.scrollIntoView({ block: 'center', behavior: 'smooth' });
      });
      cars.appendChild(b);
    });
    cars.hidden = !cars.childNodes.length;
  }

  function clear(empty) {
    idBox.value = ''; chosen.hidden = true; cars.hidden = true; cars.textContent = '';
    Object.keys(inputs).forEach(function (k) { inputs[k].readOnly = false; if (empty) inputs[k].value = ''; });
  }

  Object.keys(inputs).forEach(function (key) {
    var input = inputs[key];
    if (!input) return;
    input.setAttribute('autocomplete', 'off');
    input.addEventListener('input', function () {
      autofilled = false;
      if (input.readOnly) return;
      clearTimeout(timer);
      var q = input.value.trim(), mine = ++turn;
      if (idBox && idBox.value) return;          // already chosen: only the empty QID can still be typed
      if (q.length < 2) { hide(); return; }
      timer = setTimeout(function () {
        fetch(form.dataset.custUrl + '?q=' + encodeURIComponent(q), { credentials: 'same-origin' })
          .then(function (r) { return r.json(); })
          .then(function (j) { if (mine === turn) show(input, j.results); })
          .catch(hide);
      }, 250);
    });
    input.addEventListener('keydown', function (e) { if (e.key === 'Escape') hide(); });
  });
  document.addEventListener('click', function (e) { if (!list.contains(e.target) && !(e.target.dataset && e.target.dataset.cust)) hide(); });

  if (pick) {
    chosen.querySelector('[data-cust-change]').addEventListener('click', function () { clear(true); inputs.name.focus(); });
    if (idBox.value) { chosen.hidden = false; inputs.name.readOnly = inputs.phone.readOnly = true; }
    // the plate lookup found (or lost) a registered car: its owner is the customer
    form.addEventListener('cust:plate', function (e) {
      var d = e.detail;
      if (d && d.found) {
        hide();
        choose({ id: d.customer_id, name: d.customer_name, phone: d.customer_phone, qid: d.customer_qid, vehicles: [] });
        autofilled = true;
      } else if (autofilled) { autofilled = false; clear(true); }
    });
  }
})();
