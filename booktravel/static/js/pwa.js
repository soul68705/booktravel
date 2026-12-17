(function () {
  'use strict';
  var statusBox = document.getElementById('pwaStatus');
  var statusText = document.getElementById('pwaStatusText');
  var installButton = document.getElementById('pwaInstall');
  var userId = document.body.getAttribute('data-user-id') || '';
  var pendingStore = 'pending-bookings';
  var databaseName = 'booktravel-offline';
  var syncRunning = false;
  var installPrompt = null;
  var messages = statusBox ? {
    offline: statusBox.getAttribute('data-offline'),
    queued: statusBox.getAttribute('data-queued'),
    syncing: statusBox.getAttribute('data-syncing'),
    synced: statusBox.getAttribute('data-synced'),
    ticket: statusBox.getAttribute('data-ticket'),
    rejected: statusBox.getAttribute('data-rejected'),
    error: statusBox.getAttribute('data-sync-error'),
    storageError: statusBox.getAttribute('data-storage-error')
  } : {};

  function showMessage(message, link, linkLabel) {
    if (!statusBox || !statusText) return;
    statusText.textContent = message;
    if (link) {
      var anchor = document.createElement('a');
      anchor.href = link;
      anchor.textContent = ' ' + (linkLabel || link);
      statusText.appendChild(anchor);
    }
    statusBox.hidden = !message;
  }

  function openQueue() {
    return new Promise(function (resolve, reject) {
      if (!window.indexedDB) {
        reject(new Error('IndexedDB is not available in this browser'));
        return;
      }
      var request = indexedDB.open(databaseName, 1);
      request.onupgradeneeded = function () {
        if (!request.result.objectStoreNames.contains(pendingStore)) {
          request.result.createObjectStore(pendingStore, { keyPath: 'request_id' });
        }
      };
      request.onsuccess = function () { resolve(request.result); };
      request.onerror = function () { reject(request.error || new Error('Unable to open offline booking storage')); };
    });
  }

  function savePending(entry) {
    return openQueue().then(function (db) {
      return new Promise(function (resolve, reject) {
        var tx = db.transaction(pendingStore, 'readwrite');
        tx.objectStore(pendingStore).put(entry);
        tx.oncomplete = function () { db.close(); resolve(); };
        tx.onerror = function () { db.close(); reject(tx.error || new Error('Unable to save pending booking')); };
        tx.onabort = function () { db.close(); reject(tx.error || new Error('Saving pending booking was aborted')); };
      });
    });
  }

  function listPending() {
    return openQueue().then(function (db) {
      return new Promise(function (resolve, reject) {
        var tx = db.transaction(pendingStore, 'readonly');
        var request = tx.objectStore(pendingStore).getAll();
        request.onsuccess = function () { resolve(request.result); };
        request.onerror = function () { reject(request.error || new Error('Unable to read pending bookings')); };
        tx.oncomplete = function () { db.close(); };
        tx.onerror = function () { db.close(); reject(tx.error || new Error('Unable to read pending bookings')); };
      });
    });
  }

  function removePending(requestId) {
    return openQueue().then(function (db) {
      return new Promise(function (resolve, reject) {
        var tx = db.transaction(pendingStore, 'readwrite');
        tx.objectStore(pendingStore).delete(requestId);
        tx.oncomplete = function () { db.close(); resolve(); };
        tx.onerror = function () { db.close(); reject(tx.error || new Error('Unable to remove synced booking')); };
        tx.onabort = function () { db.close(); reject(tx.error || new Error('Removing synced booking was aborted')); };
      });
    });
  }

  function createRequestId() {
    if (window.crypto && typeof window.crypto.randomUUID === 'function') return window.crypto.randomUUID();
    if (!window.crypto || !window.crypto.getRandomValues) throw new Error('Secure request IDs are not supported');
    var bytes = new Uint8Array(16);
    window.crypto.getRandomValues(bytes);
    bytes[6] = (bytes[6] & 15) | 64;
    bytes[8] = (bytes[8] & 63) | 128;
    var hex = Array.prototype.map.call(bytes, function (byte) {
      return byte.toString(16).padStart(2, '0');
    }).join('');
    return hex.slice(0, 8) + '-' + hex.slice(8, 12) + '-' + hex.slice(12, 16) + '-' +
      hex.slice(16, 20) + '-' + hex.slice(20);
  }

  function postBooking(entry, url) {
    return fetch(url, {
      method: 'POST',
      credentials: 'same-origin',
      headers: {
        'Accept': 'application/json',
        'Content-Type': 'application/json',
        'X-CSRF-Token': entry.csrf
      },
      body: JSON.stringify({
        trip_id: entry.trip_id,
        seats: entry.seats,
        passenger: entry.passenger,
        request_id: entry.request_id
      })
    }).then(function (response) {
      var contentType = response.headers.get('content-type') || '';
      if (contentType.indexOf('application/json') === -1) {
        throw new Error('The server did not return a booking response');
      }
      return response.json().then(function (result) {
        if (response.status === 409 && result.status === 'rejected') return result;
        if (!response.ok || !result.status) throw new Error('The booking could not be synchronized');
        return result;
      });
    });
  }

  function syncPending() {
    if (syncRunning || !navigator.onLine) return;
    if (!userId) {
      showMessage('');
      return;
    }
    syncRunning = true;
    listPending().then(function (entries) {
      var mine = entries.filter(function (entry) { return String(entry.user_id) === userId; });
      if (!mine.length) {
        showMessage('');
        return;
      }
      showMessage(messages.syncing);
      var csrf = document.querySelector('meta[name="csrf-token"]');
      return mine.reduce(function (chain, entry) {
        return chain.then(function () {
          if (csrf) entry.csrf = csrf.content;
          return postBooking(entry, entry.url).then(function (result) {
            return removePending(entry.request_id).then(function () {
              return { result: result, entry: entry };
            });
          });
        });
      }, Promise.resolve()).then(function (last) {
        if (last && last.result.status === 'confirmed') {
          showMessage(messages.synced, last.result.ticket_url, messages.ticket);
        } else if (last) {
          showMessage(last.result.message || messages.rejected);
        } else {
          showMessage('');
        }
      });
    }).catch(function (error) {
      console.error('Unable to synchronize pending bookings:', error);
      showMessage(messages.error);
    }).then(function () {
      syncRunning = false;
    });
  }

  document.querySelectorAll('[data-booking-form]').forEach(function (form) {
    form.addEventListener('submit', function (event) {
      event.preventDefault();
      var csrf = form.querySelector('input[name="_csrf"]');
      var seats = form.querySelector('[name="seats"]');
      var passenger = form.querySelector('[name="passenger"]');
      var entry;
      try {
        entry = {
          request_id: createRequestId(),
          user_id: userId,
          trip_id: Number(form.getAttribute('data-trip-id')),
          seats: Number(seats.value),
          passenger: passenger.value.trim(),
          csrf: csrf.value,
          url: form.getAttribute('data-sync-url')
        };
      } catch (error) {
        console.error('Unable to prepare offline booking:', error);
        showMessage(messages.storageError);
        return;
      }

      if (!entry.passenger || !Number.isInteger(entry.trip_id) || !Number.isInteger(entry.seats)) {
        form.reportValidity();
        return;
      }

      var submit = form.querySelector('[type="submit"]');
      if (submit) submit.disabled = true;
      if (!navigator.onLine) {
        savePending(entry).then(function () {
          showMessage(messages.queued);
        }).catch(function (error) {
          console.error('Unable to store offline booking:', error);
          showMessage(messages.storageError);
        }).then(function () { if (submit) submit.disabled = false; });
        return;
      }

      showMessage(messages.syncing);
      postBooking(entry, entry.url).then(function (result) {
        if (result.status === 'confirmed') {
          window.location.assign(result.ticket_url);
          return;
        }
        showMessage(result.message || messages.rejected);
        if (submit) submit.disabled = false;
      }).catch(function (error) {
        console.error('Booking request did not complete:', error);
        savePending(entry).then(function () {
          showMessage(navigator.onLine ? messages.error : messages.queued);
        }).catch(function (storageError) {
          console.error('Unable to store booking for synchronization:', storageError);
          showMessage(messages.storageError);
        }).then(function () { if (submit) submit.disabled = false; });
      });
    });
  });

  window.addEventListener('offline', function () { showMessage(messages.offline); });
  window.addEventListener('online', syncPending);
  window.addEventListener('pageshow', syncPending);
  if (!navigator.onLine) showMessage(messages.offline);
  else syncPending();

  if ('serviceWorker' in navigator) {
    navigator.serviceWorker.register('/service-worker.js').catch(function (error) {
      console.error('Unable to register the Book Travel service worker:', error);
    });
  }

  window.addEventListener('beforeinstallprompt', function (event) {
    event.preventDefault();
    installPrompt = event;
    if (installButton) installButton.hidden = false;
  });

  if (installButton) installButton.addEventListener('click', function () {
    if (!installPrompt) return;
    installPrompt.prompt();
    installPrompt.userChoice.then(function () {
      installPrompt = null;
      installButton.hidden = true;
    }).catch(function (error) {
      console.error('Unable to show PWA installation prompt:', error);
    });
  });
})();
