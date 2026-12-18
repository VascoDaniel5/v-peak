/* ==========================================================================
   Exercise Detail Progress Charts Alpine Controller
   ========================================================================== */

window.exerciseCharts = function exerciseCharts(exerciseId) {
  return {
    hasData: false,
    chartData: null,

    renderCharts() {
      if (!this.chartData || !this.hasData) return;
      window.vpCharts.line('exOneRmCanvas', this.chartData.labels, this.chartData.est_1rms, {
        tone: 'success',
        beginAtZero: false,
      });
      window.vpCharts.bar('exVolumeCanvas', this.chartData.labels, this.chartData.volumes, {
        tone: 'accent',
      });
    },

    async init() {
      const res = await fetch(`/api/progress/${exerciseId}`);
      if (!res.ok) return;
      this.chartData = await res.json();
      this.hasData = this.chartData.labels && this.chartData.labels.length > 0;
      if (!this.hasData) return;

      this.$nextTick(() => requestAnimationFrame(() => this.renderCharts()));
      window.addEventListener('vp:theme-change', () => this.renderCharts());
    },
  };
};
