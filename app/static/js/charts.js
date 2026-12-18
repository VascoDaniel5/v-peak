/* ==========================================================================
   V-Peak Unified Chart.js Wrapper (Reads Live CSS Custom Properties)
   ========================================================================== */

window.vpCharts = (function () {
  function cssVar(name, fallback) {
    const val = getComputedStyle(document.documentElement).getPropertyValue(name).trim();
    return val || fallback;
  }

  function themeColors() {
    return {
      textMuted: cssVar('--text-muted', '#6f7785'),
      surface: cssVar('--bg-surface', '#131518'),
      canvas: cssVar('--bg-canvas', '#0c0d0f'),
      grid: cssVar('--chart-grid', 'rgba(161, 168, 179, 0.12)'),
      zero: cssVar('--chart-zero', 'rgba(243, 244, 246, 0.32)'),
      accent: cssVar('--accent', '#e4e4e7'),
      accentSoft: cssVar('--accent-soft', 'rgba(228, 228, 231, 0.1)'),
      success: cssVar('--success', '#22c55e'),
      successSoft: cssVar('--success-soft', 'rgba(34, 197, 94, 0.15)'),
      info: cssVar('--info', '#a1a8b3'),
      infoSoft: cssVar('--info-soft', 'rgba(161, 168, 179, 0.12)'),
      danger: cssVar('--danger', '#ef4444'),
      dangerSoft: cssVar('--danger-soft', 'rgba(239, 68, 68, 0.15)'),
    };
  }

  function destroyExisting(canvas) {
    if (!canvas || typeof Chart === 'undefined') return;
    const existing = Chart.getChart(canvas);
    if (existing) existing.destroy();
  }

  function baseOptions(colors, beginAtZero = true) {
    return {
      responsive: true,
      maintainAspectRatio: false,
      interaction: { mode: 'index', intersect: false },
      plugins: {
        legend: { display: false },
        tooltip: {
          backgroundColor: colors.surface,
          titleColor: cssVar('--text-primary', '#f3f4f6'),
          bodyColor: cssVar('--text-secondary', '#a1a8b3'),
          borderColor: cssVar('--border-strong', '#363c48'),
          borderWidth: 1,
          padding: 10,
          cornerRadius: 8,
          displayColors: false,
        },
      },
      scales: {
        x: {
          ticks: { color: colors.textMuted, font: { size: 11 } },
          grid: { display: false },
          border: { display: false },
        },
        y: {
          beginAtZero,
          ticks: { color: colors.textMuted, font: { size: 11 } },
          grid: { color: colors.grid },
          border: { display: false },
        },
      },
    };
  }

  function resolveTone(colors, tone) {
    if (tone === 'success') return { stroke: colors.success, fill: colors.successSoft };
    if (tone === 'info') return { stroke: colors.info, fill: colors.infoSoft };
    return { stroke: colors.accent, fill: colors.accentSoft };
  }

  function line(canvasOrId, labels, values, { tone = 'accent', beginAtZero = false } = {}) {
    const el = typeof canvasOrId === 'string' ? document.getElementById(canvasOrId) : canvasOrId;
    if (!el || typeof Chart === 'undefined') return null;
    destroyExisting(el);

    const colors = themeColors();
    const t = resolveTone(colors, tone);

    return new Chart(el, {
      type: 'line',
      data: {
        labels,
        datasets: [{
          data: values,
          borderColor: t.stroke,
          backgroundColor: t.fill,
          borderWidth: 2,
          pointBackgroundColor: t.stroke,
          pointBorderColor: colors.surface,
          pointBorderWidth: 1.5,
          pointRadius: 3.5,
          pointHoverRadius: 5,
          tension: 0.25,
          fill: true,
        }],
      },
      options: baseOptions(colors, beginAtZero),
    });
  }

  function bar(canvasOrId, labels, values, { tone = 'accent' } = {}) {
    const el = typeof canvasOrId === 'string' ? document.getElementById(canvasOrId) : canvasOrId;
    if (!el || typeof Chart === 'undefined') return null;
    destroyExisting(el);

    const colors = themeColors();
    const t = resolveTone(colors, tone);

    return new Chart(el, {
      type: 'bar',
      data: {
        labels,
        datasets: [{
          data: values,
          backgroundColor: t.stroke,
          borderRadius: 5,
          barPercentage: 0.72,
          categoryPercentage: 0.8,
          maxBarThickness: 72,
        }],
      },
      options: baseOptions(colors, true),
    });
  }

  function deltaBar(canvasOrId, labels, deltas, rawDeltas, comparedCounts) {
    const el = typeof canvasOrId === 'string' ? document.getElementById(canvasOrId) : canvasOrId;
    if (!el || typeof Chart === 'undefined') return null;
    destroyExisting(el);

    const colors = themeColors();
    const opts = baseOptions(colors, false);

    opts.plugins.tooltip.callbacks = {
      label: (ctx) => {
        const idx = ctx.dataIndex;
        const count = comparedCounts[idx] || 0;
        if (count === 0) return 'Baseline session (no previous 1RM to compare)';
        const pct = deltas[idx];
        const raw = rawDeltas[idx];
        const pctSign = pct > 0 ? '+' : '';
        const rawSign = raw > 0 ? '+' : '';
        return `${pctSign}${pct}% (avg ${rawSign}${raw} across ${count} ${count === 1 ? 'exercise' : 'exercises'})`;
      },
    };

    opts.scales.y.ticks.callback = (val) => (val > 0 ? '+' : '') + val + '%';
    opts.scales.y.grid = {
      color: (ctx) => (ctx.tick.value === 0 ? colors.zero : colors.grid),
      lineWidth: (ctx) => (ctx.tick.value === 0 ? 1.5 : 1),
    };

    return new Chart(el, {
      type: 'bar',
      data: {
        labels,
        datasets: [{
          data: deltas,
          backgroundColor: deltas.map((v) => (v > 0 ? colors.success : v < 0 ? colors.danger : colors.textMuted)),
          borderRadius: 5,
          barPercentage: 0.72,
          categoryPercentage: 0.8,
          maxBarThickness: 72,
        }],
      },
      options: opts,
    });
  }

  return { line, bar, deltaBar };
})();
