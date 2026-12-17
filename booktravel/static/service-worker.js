'use strict';

var CACHE_NAME = 'booktravel-static-v8';
var CORE_ASSETS = [
  '/static/css/app.css',
  '/static/js/app.js',
  '/static/js/map.js',
  '/static/js/pwa.js',
  '/static/js/qr-scan.js',
  '/static/vendor/html5-qrcode.min.js',
  '/static/img/hero.jpg',
  '/static/img/pwa-icon.svg',
  '/static/manifest.webmanifest',
  '/static/offline.html'
];

self.addEventListener('install', function (event) {
  event.waitUntil(caches.open(CACHE_NAME).then(function (cache) {
    return cache.addAll(CORE_ASSETS);
  }).then(function () {
    return self.skipWaiting();
  }));
});

self.addEventListener('activate', function (event) {
  event.waitUntil(caches.keys().then(function (keys) {
    return Promise.all(keys.filter(function (key) {
      return key.indexOf('booktravel-static-') === 0 && key !== CACHE_NAME;
    }).map(function (key) {
      return caches.delete(key);
    }));
  }).then(function () {
    return self.clients.claim();
  }));
});

self.addEventListener('fetch', function (event) {
  var request = event.request;
  var url = new URL(request.url);
  if (request.method !== 'GET' || url.origin !== self.location.origin) return;

  if (request.mode === 'navigate') {
    event.respondWith(fetch(request).catch(function () {
      return caches.match('/static/offline.html');
    }));
    return;
  }

  if (url.pathname.indexOf('/static/') === 0) {
    event.respondWith(fetch(request).then(function (response) {
      if (response.ok) {
        var copy = response.clone();
        caches.open(CACHE_NAME).then(function (cache) {
          return cache.put(request, copy);
        });
      }
      return response;
    }).catch(function () {
      return caches.match(request);
    }));
  }
});
