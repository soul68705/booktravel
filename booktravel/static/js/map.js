/* Maps use Leaflet + OpenStreetMap tiles (needs an internet connection in the visitor's browser). */
window.BTMap = (function () {
  'use strict';
  var BURUNDI = [-3.35, 29.9];

  function setStatus(el, message) {
    var status = el.nextElementSibling;
    if (!status || !status.hasAttribute('data-map-status')) return;
    status.textContent = message;
    status.hidden = !message;
  }

  function base() {
    var el = document.getElementById('map');
    if (!el) return null;
    if (!window.L) {
      setStatus(el, el.getAttribute('data-map-unavailable') || '');
      return null;
    }
    var map = L.map(el, { scrollWheelZoom: false }).setView(BURUNDI, 8);
    var tiles = L.tileLayer('https://tile.openstreetmap.org/{z}/{x}/{y}.png', {
      maxZoom: 18, attribution: '&copy; OpenStreetMap contributors'
    });
    tiles.on('tileerror', function () {
      el._btTileError = true;
      setStatus(el, el.getAttribute('data-map-unavailable') || '');
    });
    tiles.addTo(map);
    return { map: map, el: el };
  }

  function drawRoute(map, r, group) {
    var a = [r.olat, r.olng], b = [r.dlat, r.dlng];
    L.polyline([a, b], { color: '#14c82a', weight: 5, opacity: .9 }).addTo(group);
    L.circleMarker(a, { radius: 8, color: '#0a3fd1', fillColor: '#0a3fd1', fillOpacity: 1 }).bindTooltip(r.origin, { permanent: true, direction: 'top' }).addTo(group);
    L.circleMarker(b, { radius: 8, color: '#14c82a', fillColor: '#14c82a', fillOpacity: 1 }).bindTooltip(r.dest, { permanent: true, direction: 'top' }).addTo(group);
  }

  /* Home / trips / trip detail: draws the routes given in data-routes, or the route
     picked in the "From"/"To" selects (cities come from /api/cities). */
  function initHome() {
    var m = base(); if (!m) return;
    var map = m.map, group = L.layerGroup().addTo(map), cities = {};
    var routes = [];
    var routeDataError = false;
    try {
      routes = JSON.parse(m.el.getAttribute('data-routes') || '[]');
      if (!Array.isArray(routes)) throw new Error('Invalid map routes');
    } catch (e) {
      routeDataError = true;
      console.error('Unable to parse map routes:', e);
      setStatus(m.el, m.el.getAttribute('data-map-error') || '');
    }

    function fit(pts) { if (pts.length) map.fitBounds(L.latLngBounds(pts).pad(0.3)); }

    function showRoutes(items) {
      group.clearLayers(); var pts = [];
      items.forEach(function (r) { drawRoute(map, r, group); pts.push([r.olat, r.olng], [r.dlat, r.dlng]); });
      fit(pts);
    }

    if (routes.length) showRoutes(routes);
    setStatus(m.el, m.el.getAttribute('data-map-loading') || '');
    fetch('/api/cities', { headers: { Accept: 'application/json' } }).then(function (r) {
      if (!r.ok) throw new Error('Cities request failed: ' + r.status);
      return r.json();
    }).then(function (list) {
      if (!Array.isArray(list)) throw new Error('Invalid cities response');
      list.forEach(function (c) { cities[c.id] = c; });
      if (!routes.length) list.forEach(function (c) {
        L.circleMarker([c.lat, c.lng], { radius: 6, color: '#0a3fd1', fillOpacity: .9 }).bindTooltip(c.name).addTo(map);
      });
      var o = document.getElementById('fOrigin'), d = document.getElementById('fDest');
      function pick() {
        var a = cities[o && o.value], b = cities[d && d.value];
        if (!a || !b || a.id === b.id) {
          if (routes.length) showRoutes(routes);
          else group.clearLayers();
          return;
        }
        showRoutes([{ origin: a.name, dest: b.name, olat: a.lat, olng: a.lng, dlat: b.lat, dlng: b.lng }]);
      }
      if (o && d) { o.addEventListener('change', pick); d.addEventListener('change', pick); if (!routes.length) pick(); }
      setStatus(m.el, routeDataError
        ? (m.el.getAttribute('data-map-error') || '')
        : (m.el._btTileError ? (m.el.getAttribute('data-map-unavailable') || '') : ''));
    }).catch(function (error) {
      console.error('Unable to load map cities:', error);
      setStatus(m.el, m.el._btTileError
        ? (m.el.getAttribute('data-map-unavailable') || '')
        : (m.el.getAttribute('data-map-error') || ''));
    });
  }

  /* Government dashboard: line thickness = number of passengers */
  function initDemand() {
    var m = base(); if (!m) return;
    var data = [];
    try {
      data = JSON.parse(m.el.getAttribute('data-demand') || '[]');
      if (!Array.isArray(data)) throw new Error('Invalid demand routes');
    } catch (e) {
      console.error('Unable to parse map demand:', e);
      setStatus(m.el, m.el.getAttribute('data-map-error') || '');
      return;
    }
    if (!data.length) {
      setStatus(m.el, m.el.getAttribute('data-map-empty') || '');
      return;
    }
    var max = Math.max.apply(null, data.map(function (r) { return r.passengers; }).concat([1])), pts = [];
    data.forEach(function (r) {
      var w = 2 + 10 * (r.passengers / max);
      var line = L.polyline([[r.olat, r.olng], [r.dlat, r.dlng]], { color: '#0a3fd1', weight: w, opacity: .6 }).addTo(m.map);
      line.bindTooltip(r.origin + ' → ' + r.dest + ': ' + r.passengers);
      L.circleMarker([r.olat, r.olng], { radius: 5, color: '#14c82a', fillOpacity: 1 }).addTo(m.map);
      L.circleMarker([r.dlat, r.dlng], { radius: 5, color: '#14c82a', fillOpacity: 1 }).addTo(m.map);
      pts.push([r.olat, r.olng], [r.dlat, r.dlng]);
    });
    if (pts.length) m.map.fitBounds(L.latLngBounds(pts).pad(0.2));
  }

  return { initHome: initHome, initDemand: initDemand };
})();
