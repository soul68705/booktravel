(function () {
  'use strict';
  var $ = function (s) { return document.querySelector(s); };

  // language switcher
  var ls = $('#langSel');
  if (ls) ls.addEventListener('change', function () {
    location.href = '/lang/' + ls.value + '?next=' + encodeURIComponent(ls.getAttribute('data-next') || '/');
  });

  // light / dark theme
  var tb = $('#themeBtn');
  if (tb) tb.addEventListener('click', function () {
    var next = document.documentElement.getAttribute('data-theme') === 'dark' ? 'light' : 'dark';
    document.documentElement.setAttribute('data-theme', next);
    try { localStorage.setItem('bt_theme', next); } catch (e) {}
  });

  // mobile menu
  var mb = $('#menuBtn'), nav = $('#nav');
  if (mb) mb.addEventListener('click', function () {
    var open = nav.classList.toggle('open');
    mb.setAttribute('aria-expanded', open ? 'true' : 'false');
  });

  // live total on the booking form
  var sel = $('#seatSel'), out = $('#totalOut');
  if (sel && out) {
    var upd = function () {
      var v = parseInt(sel.value, 10) * parseInt(sel.getAttribute('data-price'), 10);
      out.textContent = String(v).replace(/\B(?=(\d{3})+(?!\d))/g, ' ') + ' FBu';
    };
    sel.addEventListener('change', upd); upd();
  }

  // auto-hide flash messages
  setTimeout(function () {
    var f = document.querySelector('.flashes');
    if (f) f.style.display = 'none';
  }, 8000);
})();
// close the phone menu when tapping outside it
document.addEventListener('click', function (e) {
  var n = document.getElementById('nav'), b = document.getElementById('menuBtn');
  if (n && n.classList.contains('open') && !n.contains(e.target) && !b.contains(e.target)) {
    n.classList.remove('open'); b.setAttribute('aria-expanded', 'false');
  }
});
