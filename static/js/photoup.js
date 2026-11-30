/* Photos from the phone camera are 4-12 MB. In a form marked data-compress, a chosen image is scaled to 1600px and re-encoded as JPEG
   before it is sent (faster on mobile data, and under the server's 5 MB limit). data-autosubmit sends the form as soon as the photo is ready. */
(function () {
  var MAX = 1600, QUALITY = 0.82, SKIP_BELOW = 450 * 1024;
  function load(file) {
    if (window.createImageBitmap) return createImageBitmap(file, { imageOrientation: 'from-image' }).catch(function () { return viaImg(file); });
    return viaImg(file);
  }
  function viaImg(file) {
    return new Promise(function (ok, no) {
      var u = URL.createObjectURL(file), i = new Image();
      i.onload = function () { URL.revokeObjectURL(u); ok(i); };
      i.onerror = no; i.src = u;
    });
  }
  function shrink(file) {
    if (!/^image\/(jpeg|png|webp)$/.test(file.type)) return Promise.resolve(file);
    return load(file).then(function (img) {
      var w = img.width, h = img.height, k = Math.min(1, MAX / Math.max(w, h));
      if (k === 1 && file.size < SKIP_BELOW) return file;
      var c = document.createElement('canvas'); c.width = Math.round(w * k); c.height = Math.round(h * k);
      var g = c.getContext('2d'); g.fillStyle = '#fff'; g.fillRect(0, 0, c.width, c.height); g.drawImage(img, 0, 0, c.width, c.height);
      return new Promise(function (ok) {
        c.toBlob(function (b) {
          if (!b || b.size >= file.size) return ok(file);
          ok(new File([b], file.name.replace(/\.\w+$/, '') + '.jpg', { type: 'image/jpeg', lastModified: Date.now() }));
        }, 'image/jpeg', QUALITY);
      });
    }).catch(function () { return file; });
  }
  document.addEventListener('change', function (e) {
    var input = e.target, form = input.form;
    if (!form || !form.hasAttribute('data-compress') || input.type !== 'file' || input._done) { input._done = false; return; }
    var f = input.files && input.files[0];
    if (!f) return;
    form._pending = shrink(f).then(function (small) {
      if (small !== f) {
        var dt = new DataTransfer(); dt.items.add(small); input.files = dt.files;
        input._done = true; input.dispatchEvent(new Event('change', { bubbles: true }));   // refreshes the preview, not re-compressed
      }
      form._pending = null;
      if (form.hasAttribute('data-autosubmit')) form.submit();
    });
  });
  document.addEventListener('submit', function (e) {
    var form = e.target;
    if (form._pending) { e.preventDefault(); form._pending.then(function () { if (!form.hasAttribute('data-autosubmit')) form.submit(); }); }
  }, true);
})();
