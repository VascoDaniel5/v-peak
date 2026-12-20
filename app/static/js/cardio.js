/* ==========================================================================
   Cardio Hub Alpine Controller
   ========================================================================== */

window.cardioHub = function cardioHub(defaultShowForm, defaultActivity) {
  const chartData = window.CARDIO_CHART || { labels: [], distances: [], durations: [], activities: [] };

  return {
    showForm: Boolean(defaultShowForm),
    newActivity: defaultActivity || 'Treadmill',
    hasChartData: chartData.labels.length > 0,

    localNow() {
      return window.vpLocalNow();
    },

    renderCharts() {
      if (!this.hasChartData) return;
      window.vpCharts.line('cardioDistanceCanvas', chartData.labels, chartData.distances, {
        tone: 'info',
        beginAtZero: true,
      });
      window.vpCharts.bar('cardioDurationCanvas', chartData.labels, chartData.durations, {
        tone: 'accent',
      });
    },

    init() {
      const url = new URL(window.location.href);
      if (url.searchParams.has('new')) {
        url.searchParams.delete('new');
        window.history.replaceState(null, '', url.toString());
      }
      if (!this.hasChartData) return;
      this.$nextTick(() => requestAnimationFrame(() => this.renderCharts()));
      window.addEventListener('vp:theme-change', () => this.renderCharts());
    },
  };
};
