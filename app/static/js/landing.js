(function () {
  'use strict';

  var reduceMotion = window.matchMedia('(prefers-reduced-motion: reduce)').matches;

  /* ----------------------------------------------------------------------
     Pricing period toggle
     ---------------------------------------------------------------------- */
  var billingButtons = document.querySelectorAll('.billing-btn');
  var priceValues = document.querySelectorAll('.price-value[data-monthly]');
  if (billingButtons.length) {
    billingButtons.forEach(function (button) {
      button.addEventListener('click', function () {
        var period = button.dataset.billing;
        billingButtons.forEach(function (btn) {
          var active = btn === button;
          btn.classList.toggle('is-active', active);
          btn.setAttribute('aria-pressed', String(active));
        });
        priceValues.forEach(function (value) {
          var amount = value.dataset[period];
          if (amount === undefined) return;
          value.textContent = amount === '0' ? '€0' : '€' + amount;
        });
      });
    });
  }

  /* ----------------------------------------------------------------------
     FAQ accordion
     ---------------------------------------------------------------------- */
  var faqItems = document.querySelectorAll('.faq-item');
  faqItems.forEach(function (item) {
    var trigger = item.querySelector('.faq-trigger');
    var panel = item.querySelector('.faq-panel');
    if (!trigger || !panel) return;
    trigger.addEventListener('click', function () {
      var expanded = trigger.getAttribute('aria-expanded') === 'true';
      faqItems.forEach(function (other) {
        var otherTrigger = other.querySelector('.faq-trigger');
        var otherPanel = other.querySelector('.faq-panel');
        if (!otherTrigger || !otherPanel) return;
        otherTrigger.setAttribute('aria-expanded', 'false');
        otherPanel.hidden = true;
        other.classList.remove('is-open');
      });
      if (!expanded) {
        trigger.setAttribute('aria-expanded', 'true');
        panel.hidden = false;
        item.classList.add('is-open');
      }
    });
  });

  /* ----------------------------------------------------------------------
     Hero: gentle pointer tilt on the drone frame
     ---------------------------------------------------------------------- */
  var visual = document.getElementById('hero-visual');
  var frame = visual ? visual.querySelector('[data-tilt]') : null;
  var spotlight = visual ? visual.closest('.hero-spotlight') : null;
  var finePointer = window.matchMedia('(pointer: fine)').matches;

  if (visual && frame && finePointer && !reduceMotion) {
    var raf = null;
    visual.addEventListener('pointermove', function (event) {
      if (raf) return;
      raf = requestAnimationFrame(function () {
        raf = null;
        var rect = visual.getBoundingClientRect();
        var x = (event.clientX - rect.left) / rect.width - 0.5;
        var y = (event.clientY - rect.top) / rect.height - 0.5;
        frame.style.transform =
          'rotateY(' + (x * 7).toFixed(2) + 'deg) rotateX(' + (-y * 5).toFixed(2) + 'deg) translateZ(0)';
        if (spotlight) {
          spotlight.style.setProperty('--mx', ((event.clientX / window.innerWidth) * 100).toFixed(1) + '%');
          spotlight.style.setProperty('--my', ((event.clientY / window.innerHeight) * 100).toFixed(1) + '%');
        }
      });
    });
    visual.addEventListener('pointerleave', function () {
      frame.style.transform = 'rotateY(0deg) rotateX(0deg)';
    });
  }
})();
