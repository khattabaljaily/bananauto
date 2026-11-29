/* Maps for the roadside (SOS) screens: OpenStreetMap tiles through Leaflet (vendored in static/vendor/leaflet).
   SosMap.pick  - the customer's map: a draggable pin, tap to place it, GPS moves it.
   SosMap.view  - a read-only pin (the customer's status page, the staff request page).
   SosMap.board - every open request on one map (the staff list). Text is always set with textContent, never as HTML. */
(function () {
  var TILE = 'https://tile.openstreetmap.org/{z}/{x}/{y}.png';
  var ATTR = '© <a href="https://www.openstreetmap.org/copyright" target="_blank" rel="noopener">OpenStreetMap</a>';

  function base(el, center, zoom) {
    var m = L.map(el, {scrollWheelZoom: false}).setView(center, zoom);
    L.tileLayer(TILE, {maxZoom: 19, attribution: ATTR}).addTo(m);
    return m;
  }
  function pin(color) {
    return L.divIcon({className: 'sos-pin', html: '<i style="--c:' + (color || '#ff5a4d') + '"></i>',
                      iconSize: [30, 40], iconAnchor: [15, 38], popupAnchor: [0, -34]});
  }
  function accuracy(m, lat, lng, acc) {
    return acc ? L.circle([lat, lng], {radius: acc, color: '#3b9bff', weight: 1, fillOpacity: .12}).addTo(m) : null;
  }

  window.SosMap = {
    view: function (el, lat, lng, acc) {
      var m = base(el, [lat, lng], acc > 800 ? 14 : 16);
      L.marker([lat, lng], {icon: pin()}).addTo(m);
      accuracy(m, lat, lng, acc);
      return m;
    },

    pick: function (el, o) {
      var m = base(el, o.center, o.center.length > 2 ? o.center[2] : 9), marker = null, circle = null;
      function clearCircle() { if (circle) { m.removeLayer(circle); circle = null; } }
      function put(lat, lng) {
        if (!marker) {
          marker = L.marker([lat, lng], {draggable: true, icon: pin()}).addTo(m);
          marker.on('dragend', function () { var p = marker.getLatLng(); clearCircle(); o.onManual(p.lat, p.lng); });
        } else { marker.setLatLng([lat, lng]); }
      }
      m.on('click', function (e) { put(e.latlng.lat, e.latlng.lng); clearCircle(); o.onManual(e.latlng.lat, e.latlng.lng); });
      return {
        gps: function (lat, lng, acc) {
          put(lat, lng); clearCircle(); circle = accuracy(m, lat, lng, acc);
          m.setView([lat, lng], acc > 800 ? 14 : 16);
        },
        set: function (lat, lng) { put(lat, lng); m.setView([lat, lng], 16); },
        refresh: function () { m.invalidateSize(); }
      };
    },

    board: function (el, items, center) {
      var m = base(el, center, 9), pts = [];
      items.forEach(function (r) {
        var mk = L.marker([r.lat, r.lng], {icon: pin(r.color)}).addTo(m), box = document.createElement('div'), a = document.createElement('a');
        box.style.cssText = 'font-weight:700;line-height:1.6';
        box.appendChild(document.createTextNode(r.plate + ' · ' + r.status));
        box.appendChild(document.createElement('br'));
        a.href = r.url; a.textContent = r.label; box.appendChild(a);
        mk.bindPopup(box); pts.push([r.lat, r.lng]);
      });
      if (pts.length) { m.fitBounds(pts, {padding: [40, 40], maxZoom: 15}); }
      return m;
    }
  };
})();
