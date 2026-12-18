/* ==========================================================================
   Training Division Progress Alpine Controller
   ========================================================================== */

window.divisionProgress = function divisionProgress() {
  const divisions = window.PROGRESS_DIVISIONS || [];
  const params = new URLSearchParams(window.location.search);
  const savedParam = params.get('division');
  const matched = savedParam
    ? divisions.find((d) => d.title.toLowerCase() === savedParam.toLowerCase())
    : null;

  return {
    divisions,
    selectedTitle: matched ? matched.title : (divisions.length > 0 ? divisions[0].title : ''),
    data: null,

    init() {
      if (this.selectedTitle) {
        this.loadDivision(this.selectedTitle);
      }
      window.addEventListener('vp:theme-change', () => this.renderCharts());
    },

    async loadDivision(title) {
      this.selectedTitle = title;

      const url = new URL(window.location.href);
      url.searchParams.set('division', title);
      window.history.replaceState(null, '', url.toString());

      const res = await fetch('/api/progress/division?title=' + encodeURIComponent(title));
      if (!res.ok) return;
      this.data = await res.json();

      this.$nextTick(() => {
        requestAnimationFrame(() => this.renderCharts());
      });
    },

    renderCharts() {
      if (!this.data || !this.data.labels || this.data.labels.length === 0) return;

      window.vpCharts.deltaBar(
        'divMean1rmCanvas',
        this.data.labels,
        this.data.mean_1rm_deltas || [],
        this.data.mean_1rm_raw_deltas || [],
        this.data.mean_1rm_compared_counts || []
      );
      window.vpCharts.line('divVolumeCanvas', this.data.labels, this.data.volumes || [], {
        tone: 'accent',
        beginAtZero: true,
      });
      window.vpCharts.bar('divSetsCanvas', this.data.labels, this.data.working_sets || [], {
        tone: 'success',
      });
    },
  };
};
