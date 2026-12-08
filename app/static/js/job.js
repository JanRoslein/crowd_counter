(function () {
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
    ctx.strokeStyle = '#ff9f1a';
    ctx.lineWidth = 2;
    ctx.stroke();
    ctx.fillStyle = 'rgba(255, 159, 26, 0.18)';
    ctx.fill();
    pts.forEach((p, i) => {
      ctx.beginPath(); ctx.arc(p.x, p.y, 7, 0, Math.PI * 2);
      ctx.fillStyle = '#ff9f1a'; ctx.fill();
      ctx.strokeStyle = '#fff'; ctx.lineWidth = 2; ctx.stroke();
      ctx.fillStyle = '#1a1a1a'; ctx.font = 'bold 11px sans-serif';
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
    statusBadge.textContent = status;
    statusBadge.className = 'badge badge-' + status;
  }

  function labelForStatus(status) {
    const map = {
      queued: 'Queued — waiting for worker...',
      normalizing: 'Converting video format...',
      processing: 'Starting analysis...',
      analyzing: 'Detecting and tracking people...',
      completed: 'Completed',
      failed: 'Failed'
    };
    return map[status] || ('Status: ' + status);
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
      if (!res.ok) return false;
      const data = await res.json();
      return applyData(data);
    } catch (e) {
      return false;
    }
  }

  if (cfg.initialStatus !== 'completed' && cfg.initialStatus !== 'failed') {
    const timer = setInterval(async function () {
      const done = await poll();
      if (done) clearInterval(timer);
    }, 2000);
    poll();
  } else {
    drawRoi();
  }
})();
