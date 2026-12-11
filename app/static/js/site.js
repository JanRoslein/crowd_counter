(function () {
  'use strict';

  function t(key) { var I = window.I18N || {}; return I[key] || key; }

  var root = document.documentElement;
  var reduceMotion = window.matchMedia('(prefers-reduced-motion: reduce)').matches;

  /* ----------------------------------------------------------------------
     Theme toggle (persisted in localStorage)
     ---------------------------------------------------------------------- */
  var toggle = document.getElementById('theme-toggle');
  if (toggle) {
    var syncThemeButton = function () {
      var isDark = root.dataset.theme === 'dark';
      toggle.setAttribute('aria-pressed', String(isDark));
      toggle.setAttribute('aria-label', isDark ? t('themeLight') : t('themeDark'));
    };
    syncThemeButton();
    toggle.addEventListener('click', function () {
      var next = root.dataset.theme === 'dark' ? 'light' : 'dark';
      root.dataset.theme = next;
      try { localStorage.setItem('cc-theme', next); } catch (e) {}
      syncThemeButton();
    });
  }

  /* ----------------------------------------------------------------------
     Navigation: scroll state + mobile menu
     ---------------------------------------------------------------------- */
  var nav = document.getElementById('site-nav');
  var navToggle = document.getElementById('nav-toggle');
  var mobileMenu = document.getElementById('mobile-menu');

  if (nav) {
    var onScroll = function () {
      nav.classList.toggle('is-scrolled', window.scrollY > 8);
    };
    onScroll();
    window.addEventListener('scroll', onScroll, { passive: true });
  }

  if (navToggle && mobileMenu) {
    var closeMenu = function () {
      mobileMenu.hidden = true;
      navToggle.setAttribute('aria-expanded', 'false');
      navToggle.setAttribute('aria-label', t('openMenu'));
    };
    navToggle.addEventListener('click', function () {
      var open = navToggle.getAttribute('aria-expanded') === 'true';
      if (open) {
        closeMenu();
      } else {
        mobileMenu.hidden = false;
        navToggle.setAttribute('aria-expanded', 'true');
        navToggle.setAttribute('aria-label', t('closeMenu'));
      }
    });
    mobileMenu.querySelectorAll('a').forEach(function (link) {
      link.addEventListener('click', closeMenu);
    });
    document.addEventListener('keydown', function (event) {
      if (event.key === 'Escape' && navToggle.getAttribute('aria-expanded') === 'true') {
        closeMenu();
        navToggle.focus();
      }
    });
    window.addEventListener('resize', function () {
      if (window.innerWidth > 1024) closeMenu();
    });
  }

  /* ----------------------------------------------------------------------
     Scroll restoration for POST forms marked data-preserve-scroll
     (keeps list actions like Remove from jumping back to the page top)
     ---------------------------------------------------------------------- */
  var scrollRestoreKey = 'cc-scroll-restore';

  function currentUrl() {
    return window.location.pathname + window.location.search;
  }

  document.querySelectorAll('form[data-preserve-scroll]').forEach(function (form) {
    form.addEventListener('submit', function () {
      try {
        var nextInput = form.querySelector('input[name="next"]');
        var returnTo = nextInput && nextInput.value ? nextInput.value : currentUrl();
        window.sessionStorage.setItem(scrollRestoreKey, JSON.stringify({
          returnTo: String(returnTo).split('#')[0],
          scrollY: window.scrollY || window.pageYOffset || 0
        }));
      } catch (e) {}
    });
  });

  try {
    var pendingScrollRaw = window.sessionStorage.getItem(scrollRestoreKey);
    if (pendingScrollRaw) {
      window.sessionStorage.removeItem(scrollRestoreKey);
      var pendingScroll = JSON.parse(pendingScrollRaw);
      var targetUrl = String(pendingScroll.returnTo || currentUrl()).split('#')[0];
      if (targetUrl === currentUrl()) {
        var restoreY = Number(pendingScroll.scrollY) || 0;
        window.requestAnimationFrame(function () { window.scrollTo(0, restoreY); });
        window.addEventListener('load', function () { window.scrollTo(0, restoreY); }, { once: true });
      }
    }
  } catch (e) {}

  /* ----------------------------------------------------------------------
     Scroll reveal
     ---------------------------------------------------------------------- */
  var revealTargets = document.querySelectorAll('.reveal');
  if (revealTargets.length) {
    if (reduceMotion || !('IntersectionObserver' in window)) {
      revealTargets.forEach(function (el) { el.classList.add('is-visible'); });
    } else {
      var observer = new IntersectionObserver(function (entries) {
        entries.forEach(function (entry) {
          if (entry.isIntersecting) {
            entry.target.classList.add('is-visible');
            observer.unobserve(entry.target);
          }
        });
      }, { threshold: 0.12, rootMargin: '0px 0px -8% 0px' });
      revealTargets.forEach(function (el) { observer.observe(el); });
    }
  }

  /* ----------------------------------------------------------------------
     Count-up numbers
     ---------------------------------------------------------------------- */
  var counters = document.querySelectorAll('[data-count]');
  if (counters.length) {
    if (reduceMotion || !('IntersectionObserver' in window)) {
      counters.forEach(function (el) { el.textContent = el.dataset.count; });
    } else {
      var countObserver = new IntersectionObserver(function (entries) {
        entries.forEach(function (entry) {
          if (!entry.isIntersecting) return;
          var el = entry.target;
          var target = parseFloat(el.dataset.count) || 0;
          var suffix = el.dataset.suffix || '';
          var start = null;
          var duration = 1100;

          var step = function (timestamp) {
            if (!start) start = timestamp;
            var progress = Math.min((timestamp - start) / duration, 1);
            var eased = 1 - Math.pow(1 - progress, 3);
            el.textContent = Math.round(target * eased).toLocaleString(window.APP_LOCALE || 'en') + suffix;
            if (progress < 1) requestAnimationFrame(step);
          };
          requestAnimationFrame(step);
          countObserver.unobserve(el);
        });
      }, { threshold: 0.5 });
      counters.forEach(function (el) { countObserver.observe(el); });
    }
  }
})();
