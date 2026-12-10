(function () {
  const I18N = window.I18N || {};
  function t(key) { return I18N[key] || key; }

  const videoInput = document.getElementById('video-input');
  const video = document.getElementById('video-preview');
  const canvas = document.getElementById('roi-canvas');
  const wrap = document.getElementById('roi-wrap');
  const placeholder = document.getElementById('roi-placeholder');
  const roiInput = document.getElementById('roi-input');
  const status = document.getElementById('roi-status');
  const clearBtn = document.getElementById('btn-clear');
  const rectBtn = document.getElementById('btn-rect');
  const form = document.getElementById('upload-form');
  if (!videoInput || !canvas) return;

  const ctx = canvas.getContext('2d');
  let points = []; // normalized {x,y}
  let dragging = -1;
  const R = 8;

  function setStatus(msg, ok) {
    // msg is a translated string; insert as text (never innerHTML) to stay safe.
    status.innerHTML = '';
    const dot = document.createElement('span');
    dot.className = 'status-dot ' + (ok ? 'status-ok' : 'status-warn');
    dot.setAttribute('aria-hidden', 'true');
    status.appendChild(dot);
    status.appendChild(document.createTextNode(msg));
  }

  function syncCanvas() {
    const rect = video.getBoundingClientRect();
    canvas.width = Math.round(rect.width);
    canvas.height = Math.round(rect.height);
    draw();
  }

  function toNorm(evt) {
    const rect = canvas.getBoundingClientRect();
    const x = Math.min(1, Math.max(0, (evt.clientX - rect.left) / rect.width));
    const y = Math.min(1, Math.max(0, (evt.clientY - rect.top) / rect.height));
    return { x: x, y: y };
  }

  function toPx(p) {
    return { x: p.x * canvas.width, y: p.y * canvas.height };
  }

  function draw() {
    ctx.clearRect(0, 0, canvas.width, canvas.height);
    if (points.length === 0) return;
    const pts = points.map(toPx);

    if (pts.length >= 2) {
      ctx.beginPath();
      ctx.moveTo(pts[0].x, pts[0].y);
      for (let i = 1; i < pts.length; i++) ctx.lineTo(pts[i].x, pts[i].y);
      if (pts.length === 4) ctx.closePath();
      ctx.strokeStyle = '#3a5a40';
      ctx.lineWidth = 2;
      ctx.stroke();
      if (pts.length === 4) {
        ctx.fillStyle = 'rgba(58, 90, 64, 0.18)';
        ctx.fill();
      }
    }

    pts.forEach((p, i) => {
      ctx.beginPath();
      ctx.arc(p.x, p.y, R, 0, Math.PI * 2);
      ctx.fillStyle = '#c98a6a';
      ctx.fill();
      ctx.strokeStyle = '#fff';
      ctx.lineWidth = 2;
      ctx.stroke();
      ctx.fillStyle = '#241a14';
      ctx.font = 'bold 11px sans-serif';
      ctx.textAlign = 'center';
      ctx.textBaseline = 'middle';
      ctx.fillText(String(i + 1), p.x, p.y);
    });

    roiInput.value = JSON.stringify(points.map(p => ({ x: +p.x.toFixed(5), y: +p.y.toFixed(5) })));
    if (points.length === 4) {
      setStatus(t('areaSet'), true);
    } else {
      setStatus(t('areaProgress').replace('{n}', String(points.length)), false);
    }
  }

  function hitTest(evt) {
    const rect = canvas.getBoundingClientRect();
    const mx = evt.clientX - rect.left;
    const my = evt.clientY - rect.top;
    for (let i = points.length - 1; i >= 0; i--) {
      const p = toPx(points[i]);
      const dx = mx - p.x;
      const dy = my - p.y;
      if (dx * dx + dy * dy <= (R + 4) * (R + 4)) return i;
    }
    return -1;
  }

  canvas.addEventListener('mousedown', function (evt) {
    const hit = hitTest(evt);
    if (hit >= 0) {
      dragging = hit;
      return;
    }
    if (points.length < 4) {
      points.push(toNorm(evt));
      draw();
    }
  });

  window.addEventListener('mousemove', function (evt) {
    if (dragging < 0) return;
    points[dragging] = toNorm(evt);
    draw();
  });

  window.addEventListener('mouseup', function () { dragging = -1; });

  // Touch support
  canvas.addEventListener('touchstart', function (evt) {
    if (!evt.touches.length) return;
    const t = evt.touches[0];
    const fake = { clientX: t.clientX, clientY: t.clientY };
    const hit = hitTest(fake);
    if (hit >= 0) { dragging = hit; evt.preventDefault(); return; }
    if (points.length < 4) { points.push(toNorm(fake)); draw(); evt.preventDefault(); }
  }, { passive: false });
  canvas.addEventListener('touchmove', function (evt) {
    if (dragging < 0 || !evt.touches.length) return;
    const t = evt.touches[0];
    points[dragging] = toNorm({ clientX: t.clientX, clientY: t.clientY });
    draw();
    evt.preventDefault();
  }, { passive: false });
  canvas.addEventListener('touchend', function () { dragging = -1; });

  function setRect() {
    points = [
      { x: 0.2, y: 0.2 },
      { x: 0.8, y: 0.2 },
      { x: 0.8, y: 0.8 },
      { x: 0.2, y: 0.8 }
    ];
    draw();
  }

  clearBtn.addEventListener('click', function () { points = []; roiInput.value = ''; draw(); setStatus(t('areaNotSet'), false); });
  rectBtn.addEventListener('click', setRect);

  videoInput.addEventListener('change', function () {
    const file = videoInput.files && videoInput.files[0];
    if (!file) return;
    const url = URL.createObjectURL(file);
    video.src = url;
    video.style.display = 'block';
    placeholder.style.display = 'none';
    video.addEventListener('loadedmetadata', function () {
      syncCanvas();
      if (points.length === 0) setRect();
    }, { once: true });
  });

  window.addEventListener('resize', function () { if (video.src) syncCanvas(); });
  video.addEventListener('loadeddata', syncCanvas);

  form.addEventListener('submit', function (e) {
    if (points.length !== 4) {
      e.preventDefault();
      setStatus(t('needFourPoints'), false);
      wrap.scrollIntoView({ behavior: 'smooth', block: 'center' });
    }
  });

  // initialize
  roiInput.value = '';
  setStatus(t('areaNotSet'), false);
})();
