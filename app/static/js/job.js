(function () {
  const I18N = window.I18N || {};
  function t(key) { return I18N[key] || key; }

  const cfg = window.JOB_CONFIG || {};
  const video = document.getElementById('video-preview');
  const canvas = document.getElementById('roi-canvas');
  const resultVideo = document.getElementById('result-video');
  const resultSection = document.getElementById('result-video-section');
  const progressBlock = document.getElementById('progress-block');
  const progressBar = document.getElementById('progress-bar');
  const progressText = document.getElementById('progress-text');
  const progressPct = document.getElementById('progress-pct');
  const statusBadge = document.getElementById('status-badge');
  const statUnique = document.getElementById('stat-unique');
  const statConcurrent = document.getElementById('stat-concurrent');
  const statFrames = document.getElementById('stat-frames');
  const statDuration = document.getElementById('stat-duration');
  const errorBlock = document.getElementById('error-block');
  const errorText = document.getElementById('error-text');
  const resultActions = document.getElementById('result-actions');
  const downloadJson = document.getElementById('download-json');

  function drawRoi() {
    if (!canvas || !video || !cfg.roi) return;
    const rect = video.getBoundingClientRect();
    canvas.width = Math.round(rect.width);
    canvas.height = Math.round(rect.height);
    const ctx = canvas.getContext('2d');
    ctx.clearRect(0, 0, canvas.width, canvas.height);
    const pts = cfg.roi.map(p => ({ x: p.x * canvas.width, y: p.y * canvas.height }));
    if (pts.length < 2) return;
    ctx.beginPath();
    ctx.moveTo(pts[0].x, pts[0].y);
    for (let i = 1; i < pts.length; i++) ctx.lineTo(pts[i].x, pts[i].y);
    ctx.closePath();
    ctx.strokeStyle = '#3a5a40';
    ctx.lineWidth = 2;
    ctx.stroke();
    ctx.fillStyle = 'rgba(58, 90, 64, 0.18)';
    ctx.fill();
    pts.forEach((p, i) => {
      ctx.beginPath(); ctx.arc(p.x, p.y, 7, 0, Math.PI * 2);
      ctx.fillStyle = '#c98a6a'; ctx.fill();
      ctx.strokeStyle = '#fff'; ctx.lineWidth = 2; ctx.stroke();
      ctx.fillStyle = '#241a14'; ctx.font = 'bold 11px sans-serif';
      ctx.textAlign = 'center'; ctx.textBaseline = 'middle';
      ctx.fillText(String(i + 1), p.x, p.y);
    });
  }

  if (video) {
    video.addEventListener('loadedmetadata', drawRoi);
    video.addEventListener('loadeddata', drawRoi);
    window.addEventListener('resize', drawRoi);
  }

  function setBadge(status) {
    statusBadge.textContent = labelForBadge(status);   // translated short label; CSS class keeps raw token
    statusBadge.className = 'badge badge-' + status;
  }

  function labelForBadge(status) {
    const map = {
      queued: 'badgeQueued',
      pending: 'badgePending',
      processing: 'badgeProcessing',
      normalizing: 'badgeNormalizing',
      analyzing: 'badgeAnalyzing',
      completed: 'badgeCompleted',
      success: 'badgeSuccess',
      failed: 'badgeFailed',
      error: 'badgeError'
    };
    return t(map[status] || 'badgeUnknown');
  }

  function labelForStatus(status) {
    const map = {
      queued: 'statusQueued',
      normalizing: 'statusNormalizing',
      processing: 'statusProcessing',
      analyzing: 'statusAnalyzing',
      completed: 'statusCompleted',
      failed: 'statusFailed'
    };
    if (map[status]) return t(map[status]);
    return t('statusPrefix') + ' ' + status;
  }

  function applyData(d) {
    setBadge(d.status);
    progressBar.style.width = (d.progress || 0) + '%';
    progressPct.textContent = (d.progress || 0) + '%';
    progressText.textContent = labelForStatus(d.status);
    if (d.unique_count !== null && d.unique_count !== undefined) statUnique.textContent = d.unique_count;
    if (d.max_concurrent_in_area !== null && d.max_concurrent_in_area !== undefined) statConcurrent.textContent = d.max_concurrent_in_area;

    if (d.error_message) {
      errorBlock.style.display = 'block';
      errorText.textContent = d.error_message;
    }

    if (d.completed) {
      progressBlock.style.display = 'none';
      if (d.status === 'completed') {
        resultActions.style.display = 'block';
        if (d.result_json_url) { downloadJson.href = d.result_json_url; downloadJson.style.display = 'inline-block'; }
        if (d.result_video_url) {
          if (!resultVideo.getAttribute('src')) {
            resultVideo.src = d.result_video_url;
          }
          resultSection.style.display = 'block';
        }
      }
      return true;
    }
    return false;
  }

  async function poll() {
    try {
      const res = await fetch(cfg.statusUrl, { credentials: 'same-origin' });
      if (res.status === 304) return false; // unchanged since last poll (ETag hit)
      if (!res.ok) return false;
      const data = await res.json();
      return applyData(data);
    } catch (e) {
      return false;
    }
  }

  if (cfg.initialStatus !== 'completed' && cfg.initialStatus !== 'failed') {
    // Fast polling for the first minute, then back off to reduce server load
    // on long jobs. Stops when the job completes or fails.
    const FAST_MS = 2000;
    const SLOW_MS = 5000;
    const slowAfter = Date.now() + 60000;
    let timer = null;
    async function tick() {
      const done = await poll();
      if (done) { clearInterval(timer); return; }
      const interval = Date.now() < slowAfter ? FAST_MS : SLOW_MS;
      if (timer !== null && tick._last !== interval) {
        clearInterval(timer);
        timer = setInterval(tick, interval);
      }
      tick._last = interval;
    }
    timer = setInterval(tick, FAST_MS);
    poll();
  } else {
    drawRoi();
  }
})();
