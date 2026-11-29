/* BananAuto — global page spinner (same behaviour as Wakeel / enjazpms).
   Reference-counted: every show() needs a hide(). It comes up on page navigation (links, form submits) and on
   AJAX calls that ask for it; a 15 s safety timer means it can never get stuck. AJAX calls wait 150 ms before
   showing it, so quick ones don't flash. Opt out with data-no-spinner on a link or form. */
var BaSpinner = (function () {
  var _el = null, _count = 0, _safety = null, _delay = null;
  function _getEl() { return _el || (_el = document.getElementById('baSpinner')); }
  function _doShow() { var s = _getEl(); if (s) s.classList.add('active'); }
  function _doHide() { clearTimeout(_delay); _delay = null; var s = _getEl(); if (s) s.classList.remove('active'); }
  function show(delayed) {
    _count++; clearTimeout(_safety); _safety = setTimeout(forceHide, 15000);
    if (delayed) { if (!_delay) _delay = setTimeout(_doShow, 150); } else _doShow();
  }
  function hide() { _count = Math.max(0, _count - 1); if (_count === 0) { clearTimeout(_safety); _doHide(); } }
  function forceHide() { clearTimeout(_safety); _count = 0; _doHide(); }
  // fetch() that shows the spinner while it runs (for actions; live lookups use plain fetch)
  function fetch(url, opts) { show(true); return window.fetch(url, opts).finally(hide); }
  return { show: show, hide: hide, forceHide: forceHide, fetch: fetch };
})();

// pageshow fires on normal loads and on back/forward (bfcache) restores, so the spinner never stays up after going back.
window.addEventListener('pageshow', function () { BaSpinner.forceHide(); });
window.addEventListener('load', function () { BaSpinner.forceHide(); });

// Navigation links: skip in-page anchors, new tabs, downloads, other sites, and when offline.
document.addEventListener('click', function (e) {
  if (e.defaultPrevented || e.button !== 0 || e.ctrlKey || e.metaKey || e.shiftKey || !navigator.onLine) return;
  var link = e.target.closest && e.target.closest('a[href]');
  if (!link) return;
  var href = link.getAttribute('href') || '';
  if (!href || /^(#|javascript:|mailto:|tel:|whatsapp:|sms:)/i.test(href)) return;
  if (link.target === '_blank' || link.hasAttribute('download') || link.hasAttribute('data-no-spinner')) return;
  if (/\/(download|export|pdf)\/|\.(txt|csv|png|jpe?g|pdf|zip|xlsx?)(\?|$)/i.test(href)) return;  // files: the page stays put
  if (link.origin && link.origin !== location.origin) return;
  BaSpinner.show();
});

// Forms that navigate (AJAX/offline forms call preventDefault, so they're skipped).
document.addEventListener('submit', function (e) {
  var f = e.target;
  if (e.defaultPrevented || f.target === '_blank' || f.hasAttribute('data-no-spinner') || !navigator.onLine) return;
  if ((f.getAttribute('method') || 'get').toLowerCase() === 'get' && /\/(export|download|pdf)\//i.test(f.action)) return;
  BaSpinner.show();
});

// jQuery AJAX (DataTables) shares the spinner. Requests made with `global: false` stay silent.
document.addEventListener('DOMContentLoaded', function () {
  if (!window.jQuery) return;
  jQuery(document).on('ajaxSend', function () { BaSpinner.show(true); }).on('ajaxComplete', function () { BaSpinner.hide(); });
});
