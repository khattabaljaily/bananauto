/* One box for "what was done": type a free item / labour, or type a stock part's name.
   The markup is templates/workorders/_itemfields.html; every .itemf found on the page is wired independently
   (the invoice editor has one per added line). A match with the stock list links the hidden part, fills the price and
   shows a chip with what is on hand; anything else stays a free line whose kind (labour / parts) the user picks. */
(function () {
  function init(box) {
    var q = function (k) { return box.querySelector('[data-if="' + k + '"]'); };
    var desc = q('desc'), part = q('part'), kind = q('kind'), price = q('price'), chip = box.querySelector('.itemf-chip');
    var list = box.querySelector('datalist');
    if (!desc || !part || !list) return;
    desc.setAttribute('list', list.id);
    var opts = {};
    list.querySelectorAll('option').forEach(function (o) { opts[o.value.trim().toLowerCase()] = o; });
    var auto = '';   // the price we filled in ourselves: replaced on a new match, never over a price the user typed
    function sync() {
      var o = opts[desc.value.trim().toLowerCase()];
      if (o) {
        part.value = o.dataset.pk;
        if (kind) { kind.value = 'part'; kind.style.display = 'none'; }
        if (price && (price.value === '' || price.value === auto)) { price.value = auto = o.dataset.price; }
        chip.textContent = chip.dataset.stock.replace('%q', o.dataset.qty + ' ' + o.dataset.unit);
        chip.className = 'itemf-chip on' + (o.dataset.low === '1' ? ' low' : '');
      } else {
        part.value = '';
        if (kind) kind.style.display = '';
        if (price && price.value === auto) { price.value = ''; auto = ''; }
        chip.textContent = desc.value.trim() ? chip.dataset.free : '';
        chip.className = 'itemf-chip' + (desc.value.trim() ? ' free' : '');
      }
    }
    desc.addEventListener('input', sync);
    desc.addEventListener('change', sync);
    sync();
  }
  function all() { document.querySelectorAll('.itemf').forEach(function (b) { if (!b.dataset.ready) { b.dataset.ready = 1; init(b); } }); }
  if (document.readyState !== 'loading') all(); else document.addEventListener('DOMContentLoaded', all);
})();
