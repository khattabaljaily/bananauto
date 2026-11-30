/* Data tables: DataTables on desktop (sorting, 15 per page); on phones the same <table> is restyled as cards (CSS, night.css)
   and gets a sort picker, because the header row is hidden there.

   Markup contract — <table class="dt"> plus, on header cells:
     data-m="title"   big first line of the card        data-m="aside"  badge in the card's top corner
     data-m="hide"    left out of the card              (empty header = action buttons: footer of the card, not sortable)
   A cell may carry data-order="…" when its text is not what should be sorted (badges, "5 / 12", dates inside badges …).
   A table whose body is only an "empty" row is left alone. */
(function () {
  var $ = window.jQuery;
  if (!$ || !$.fn.DataTable) return;
  var T = window.DT_I18N || {};
  var PAGE = 15;
  $.fn.dataTable.ext.errMode = 'none';   // never the library's browser alert

  function plateKey(td) {  // plates draw several words; sort by the number they carry
    var n = td.querySelector('.plate .no, .plate .p-lat, .plate .p-ar, .plate .dc');
    return n ? n.textContent.replace(/\s+/g, '') : null;
  }

  function prepare(table) {
    var heads = Array.prototype.slice.call(table.querySelectorAll('thead th'));
    var rows = table.querySelectorAll('tbody tr');
    heads.forEach(function (th, i) {
      var label = th.textContent.trim();
      var role = th.dataset.m || (label ? '' : 'actions');
      if (role === 'actions') th.classList.add('no-sort');
      rows.forEach(function (tr) {
        var td = tr.children[i];
        if (!td) return;
        if (label && !td.hasAttribute('data-label')) td.setAttribute('data-label', label);
        if (role) td.classList.add('m-' + role);
        if (role === 'actions' && !td.querySelector('a,button,form,input')) td.classList.add('m-none');
        if (!td.hasAttribute('data-order')) {
          var k = plateKey(td);
          if (k) td.setAttribute('data-order', k);
        }
      });
    });
    return heads;
  }

  function mobileSort(table, dt, heads) {
    var cols = [];
    heads.forEach(function (th, i) { if (!th.classList.contains('no-sort') && th.textContent.trim()) cols.push([i, th.textContent.trim()]); });
    if (!cols.length) return;
    var box = document.createElement('div');
    box.className = 'dt-msort';
    var sel = document.createElement('select');
    sel.setAttribute('aria-label', T.sortBy || 'Sort by');
    var o = document.createElement('option'); o.value = ''; o.textContent = T.sortBy || 'Sort by'; sel.appendChild(o);
    cols.forEach(function (c) { var op = document.createElement('option'); op.value = c[0]; op.textContent = c[1]; sel.appendChild(op); });
    var dir = document.createElement('button');
    dir.type = 'button'; dir.className = 'dt-dir'; dir.setAttribute('aria-label', T.direction || 'Direction'); dir.textContent = '⇅';
    var asc = true;
    function apply() {
      if (sel.value === '') dt.order([]).draw(); else dt.order([+sel.value, asc ? 'asc' : 'desc']).draw();
      dir.classList.toggle('desc', !asc);
    }
    sel.addEventListener('change', apply);
    dir.addEventListener('click', function () { asc = !asc; if (sel.value !== '') apply(); else dir.classList.toggle('desc', !asc); });
    box.appendChild(sel); box.appendChild(dir);
    var wrap = table.closest('.dt-container') || table;
    wrap.parentNode.insertBefore(box, wrap);
  }

  document.querySelectorAll('table.dt').forEach(function (table) {
    if (table.querySelector('tbody td.empty')) { table.classList.add('dt-plain'); return; }
    var heads = prepare(table);
    var dt = $(table).DataTable({
      pageLength: PAGE, lengthChange: false, searching: false, info: true, autoWidth: false,
      order: [], orderCellsTop: true,
      columnDefs: [{ targets: heads.map(function (th, i) { return th.classList.contains('no-sort') ? i : -1; }).filter(function (i) { return i >= 0; }), orderable: false }],
      layout: { topStart: null, topEnd: null, bottomStart: 'info', bottomEnd: { paging: { numbers: window.innerWidth < 761 ? 3 : 7 } } },
      language: {
        info: T.info || '_START_–_END_ / _TOTAL_', infoEmpty: '', emptyTable: T.empty || '—', zeroRecords: T.empty || '—',
        paginate: { first: '«', previous: '‹', next: '›', last: '»' },
        aria: { paginate: { first: T.first || 'First', previous: T.prev || 'Previous', next: T.next || 'Next', last: T.last || 'Last' } }
      },
      drawCallback: function () {
        var p = this.api().page.info();
        this.api().table().container().classList.toggle('dt-single', p.pages <= 1);
      }
    });
    mobileSort(table, dt, heads);
  });
})();
