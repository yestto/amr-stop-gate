// SPDX-License-Identifier: Apache-2.0
(() => {
  'use strict';
  const data = JSON.parse(document.querySelector('#trace-data').textContent);
  const colors = {baseline: '#146858', candidate: '#a24520', capture: '#146858'};
  const runs = Object.entries(data.runs).map(([role, run]) => ({...run, role, color: colors[role]}));
  const events = runs.flatMap(run => Object.values(run.events));
  const start = Math.max(Math.min(...runs.map(run => run.window[0])), Math.min(-0.65, ...events) - 0.05);
  const end = Math.min(Math.max(...runs.map(run => run.window[1])), Math.max(0.5, data.delayLimit, ...events) + 0.25);
  if (!(start < end)) return;

  const panel = document.querySelector('#trace-interactive');
  const clock = document.querySelector('#trace-clock');
  const position = document.querySelector('#trace-position');
  const readouts = document.querySelector('#trace-readouts');
  clock.min = start;
  clock.max = end;
  const format = (value, unit) => value === null ? '—' : `${value.toFixed(3)} ${unit}`;
  let selectedTime;

  function sampleAt(rows, time, stepped) {
    if (!rows.length || time < rows[0][0] || time > rows.at(-1)[0]) return null;
    const next = rows.findIndex(row => row[0] >= time);
    const [rightTime, rightValue] = rows[next];
    if (next === 0 || rightTime === time) return rightValue;
    const [leftTime, leftValue] = rows[next - 1];
    return stepped ? leftValue : leftValue + (rightValue - leftValue) * (time - leftTime) / (rightTime - leftTime);
  }

  function ticksBetween(minimum, maximum, count) {
    const target = (maximum - minimum) / count;
    const scale = 10 ** Math.floor(Math.log10(target));
    const step = [1, 2, 2.5, 5, 10].map(gap => gap * scale).find(gap => gap >= target);
    if (!Number.isFinite(step) || step <= 0) return [];
    const first = Math.ceil(minimum / step);
    const last = Math.floor(maximum / step);
    return Array.from({length: Math.max(0, last - first + 1)}, (_, index) => (first + index) * step);
  }

  function paint(canvas, keys, time) {
    const clearance = keys.length === 1;
    const width = canvas.clientWidth;
    const height = canvas.clientHeight;
    const ratio = window.devicePixelRatio || 1;
    canvas.width = Math.round(width * ratio);
    canvas.height = Math.round(height * ratio);
    const ctx = canvas.getContext('2d');
    ctx.setTransform(ratio, 0, 0, ratio, 0, 0);
    const left = 50, right = width - 16, top = 12, bottom = height - 23;
    if (right <= left) return;
    const series = runs.flatMap(run => keys.map(key => ({key, rows: run[key], color: run.color})))
      .filter(trace => trace.rows.length);
    let low = 0, high = clearance ? data.clearanceLimit : 0;
    for (const {rows} of series) {
      for (const [sample, value] of rows) {
        if (sample < start || sample > end) continue;
        low = Math.min(low, value);
        high = Math.max(high, value);
      }
    }
    const span = high - low || 1;
    low -= span * 0.04;
    high += span * 0.08;
    const x = value => left + (value - start) / (end - start) * (right - left);
    const y = value => bottom - (value - low) / (high - low) * (bottom - top);
    function line(x0, y0, x1, y1, color, dash = []) {
      ctx.beginPath();
      ctx.strokeStyle = color;
      ctx.setLineDash(dash);
      ctx.moveTo(x0, y0);
      ctx.lineTo(x1, y1);
      ctx.stroke();
    }

    ctx.fillStyle = '#f6f9f7';
    ctx.fillRect(left, top, right - left, bottom - top);
    ctx.font = '11px system-ui';
    ctx.fillStyle = '#354e58';
    ctx.textAlign = 'right';
    for (const value of ticksBetween(low, high, 5)) {
      const py = y(value);
      line(left, py, right, py, '#dae5e0');
      ctx.fillText(value.toFixed(2), left - 7, py + 3, 40);
    }
    ctx.textAlign = 'center';
    for (const value of ticksBetween(start, end, width < 420 ? 4 : 7)) {
      ctx.fillText(`${value.toFixed(2)} s`, x(value), bottom + 16, 48);
    }

    ctx.save();
    ctx.beginPath();
    ctx.rect(left, top, right - left, bottom - top);
    ctx.clip();
    line(x(0), top, x(0), bottom, '#7a938d', [3, 3]);
    if (clearance) line(left, y(data.clearanceLimit), right, y(data.clearanceLimit), '#162632', [2, 4]);
    else line(x(data.delayLimit), top, x(data.delayLimit), bottom, '#162632', [2, 4]);
    for (const run of runs) {
      if (run.events.command !== undefined) line(x(run.events.command), top, x(run.events.command), bottom, run.color + '90');
    }
    for (const {key, rows, color} of series) {
      ctx.beginPath();
      ctx.strokeStyle = color;
      ctx.lineWidth = key === 'requested' ? 1.5 : 2.25;
      ctx.setLineDash(key === 'requested' ? [5, 5] : []);
      ctx.moveTo(x(rows[0][0]), y(rows[0][1]));
      for (let i = 1; i < rows.length; i++) {
        const [sample, value] = rows[i];
        if (!clearance) ctx.lineTo(x(sample), y(rows[i - 1][1]));
        ctx.lineTo(x(sample), y(value));
      }
      ctx.stroke();
    }
    ctx.lineWidth = 1;
    line(x(time), top, x(time), bottom, '#152d30');
    ctx.restore();
  }

  function show(time) {
    // Keep exact event times even if the browser rounds the slider value.
    selectedTime = Math.max(start, Math.min(end, time));
    clock.value = selectedTime;
    const stamp = format(selectedTime, 's');
    position.value = stamp;
    clock.setAttribute('aria-valuetext', `${stamp} relative to the lidar reference`);
    paint(document.querySelector('#trace-clearance'), ['clearance'], selectedTime);
    paint(document.querySelector('#trace-commands'), ['filtered', 'requested'], selectedTime);
    readouts.replaceChildren(...runs.map(run => {
      const row = document.createElement('p');
      const name = run.role[0].toUpperCase() + run.role.slice(1);
      const clearance = format(sampleAt(run.clearance, selectedTime, false), 'm');
      const requested = format(sampleAt(run.requested, selectedTime, true), 'm/s');
      const filtered = format(sampleAt(run.filtered, selectedTime, true), 'm/s');
      row.textContent = `${name} · ${clearance} clearance · requested ${requested} · filtered ${filtered}`;
      return row;
    }));
  }

  panel.hidden = false;
  clock.addEventListener('input', () => show(Number(clock.value)));
  for (const button of panel.querySelectorAll('[data-trace-time]')) {
    button.addEventListener('click', () => show(Number(button.dataset.traceTime)));
  }
  window.addEventListener('resize', () => show(selectedTime));
  show(data.initial);
})();
