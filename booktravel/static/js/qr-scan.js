(function () {
  var button = document.getElementById('startScanner');
  var reader = document.getElementById('qrReader');
  var message = document.getElementById('scannerMessage');
  var form = document.getElementById('driverBoardForm');
  var codeInput = document.getElementById('ticketCode');
  if (!button || !reader || !message || !form || !codeInput) return;

  if (typeof window.Html5Qrcode !== 'function') {
    button.disabled = true;
    message.textContent = button.dataset.unsupported || message.textContent;
    return;
  }

  var scanner;
  try {
    scanner = new window.Html5Qrcode('qrReader', {
      formatsToSupport: [window.Html5QrcodeSupportedFormats.QR_CODE],
      verbose: false
    });
  } catch (error) {
    button.disabled = true;
    message.textContent = button.dataset.unsupported || message.textContent;
    return;
  }

  var running = false;
  var starting = false;
  var submitting = false;

  function stopScanner() {
    if (!running) return Promise.resolve();
    button.disabled = true;
    return scanner.stop().then(function () {
      running = false;
      reader.hidden = true;
      button.textContent = button.dataset.start || button.textContent;
      button.disabled = false;
    }).catch(function () {
      running = false;
      reader.hidden = true;
      button.disabled = false;
      message.textContent = button.dataset.error || message.textContent;
      console.error('Unable to stop the ticket QR scanner');
    });
  }

  button.addEventListener('click', function () {
    if (running) {
      stopScanner();
      return;
    }
    if (starting) return;
    starting = true;
    submitting = false;
    button.disabled = true;
    reader.hidden = false;
    scanner.start(
      { facingMode: 'environment' },
      { fps: 10, qrbox: { width: 250, height: 250 } },
      function (decodedText) {
        if (submitting) return;
        var scanned = (decodedText || '').trim().toUpperCase();
        if (!/^BT-[A-Z0-9]{7}$/.test(scanned)) {
          message.textContent = button.dataset.invalid || message.textContent;
          return;
        }
        submitting = true;
        codeInput.value = scanned;
        stopScanner().then(function () { form.requestSubmit(); });
      }
    ).then(function () {
      starting = false;
      running = true;
      button.disabled = false;
      button.textContent = button.dataset.stop || button.textContent;
      message.textContent = button.dataset.ready || message.textContent;
    }).catch(function () {
      starting = false;
      running = false;
      reader.hidden = true;
      button.disabled = false;
      message.textContent = button.dataset.error || message.textContent;
    });
  });

  window.addEventListener('pagehide', function () {
    if (running) scanner.stop().catch(function () { console.error('Unable to close the ticket QR scanner'); });
  });
})();
