/* ==========================================================================
   V-Peak Shared App Helpers, Theme & Collapsible Sidebar Controller
   ========================================================================== */

window.vpLocalNow = function vpLocalNow() {
  const d = new Date();
  const pad = (n) => String(n).padStart(2, '0');
  return `${d.getFullYear()}-${pad(d.getMonth() + 1)}-${pad(d.getDate())}T${pad(d.getHours())}:${pad(d.getMinutes())}`;
};

window.appShell = function appShell() {
  let closeTimer = null;

  return {
    theme: document.documentElement.getAttribute('data-theme') === 'light' ? 'light' : 'dark',
    moreOpen: false,
    sidebarCollapsed: document.documentElement.getAttribute('data-sidebar') === 'collapsed',
    sidebarHover: false,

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

    toggleSidebar() {
      this.sidebarCollapsed = !this.sidebarCollapsed;
      this.sidebarHover = false;
      if (closeTimer) {
        clearTimeout(closeTimer);
        closeTimer = null;
      }
      if (this.sidebarCollapsed) {
        document.documentElement.setAttribute('data-sidebar', 'collapsed');
        localStorage.setItem('vpeak_sidebar', 'collapsed');
      } else {
        document.documentElement.removeAttribute('data-sidebar');
        localStorage.setItem('vpeak_sidebar', 'expanded');
      }
    },

    openSidebarPeek() {
      if (!this.sidebarCollapsed) return;
      if (closeTimer) {
        clearTimeout(closeTimer);
        closeTimer = null;
      }
      this.sidebarHover = true;
    },

    closeSidebarPeek() {
      if (!this.sidebarCollapsed) return;
      if (closeTimer) clearTimeout(closeTimer);
      closeTimer = setTimeout(() => {
        this.sidebarHover = false;
      }, 120);
    },
  };
};
