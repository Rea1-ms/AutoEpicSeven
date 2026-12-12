'use strict';
const stage = document.getElementById('stage');
const percent = document.getElementById('percent');
const track = document.getElementById('track');
const bar = document.getElementById('bar');
const version = document.getElementById('version');

window.aesStartup.onProgress(status => {
  if (stage.textContent !== status.stage) stage.textContent = status.stage;
  version.textContent = status.version;
  percent.textContent = `${status.percent}%`;
  track.setAttribute('aria-valuenow', status.percent);
  bar.style.transform = `scaleX(${status.percent / 100})`;
});
