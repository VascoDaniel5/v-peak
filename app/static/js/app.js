/* ==========================================================================
   V-Peak Shared App Helpers & Theme Controller
   ========================================================================== */

window.vpLocalNow = function vpLocalNow() {
  const d = new Date();
  const pad = (n) => String(n).padStart(2, '0');
  return `${d.getFullYear()}-${pad(d.getMonth() + 1)}-${pad(d.getDate())}T${pad(d.getHours())}:${pad(d.getMinutes())}`;
};

window.appShell = function appShell() {
  return {
    theme: document.documentElement.getAttribute('data-theme') === 'light' ? 'light' : 'dark',
    moreOpen: false,

    toggleTheme() {
      this.theme = this.theme === 'dark' ? 'light' : 'dark';
      if (this.theme === 'light') {
        document.documentElement.setAttribute('data-theme', 'light');
      } else {
        document.documentElement.removeAttribute('data-theme');
      }
      localStorage.setItem('vpeak_theme', this.theme);
      const meta = document.getElementById('meta-theme-color');
      if (meta) {
        meta.setAttribute('content', this.theme === 'light' ? '#f5f5f3' : '#0c0d0f');
      }
      window.dispatchEvent(new CustomEvent('vp:theme-change', { detail: { theme: this.theme } }));
    },
  };
};
