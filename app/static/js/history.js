/* ==========================================================================
   Activity History Calendar Alpine Controller
   ========================================================================== */

window.historyCalendar = function historyCalendar() {
  const now = new Date();
  const todayStr = `${now.getFullYear()}-${String(now.getMonth() + 1).padStart(2, '0')}-${String(now.getDate()).padStart(2, '0')}`;
  const DEFAULT_VISIBLE = 5;

  return {
    year: now.getFullYear(),
    month: now.getMonth(),
    selectedDate: null,
    filter: 'all', // 'all' | 'workout' | 'cardio'
    search: '',
    showAllSessions: false,
    workoutsByDate: window.HISTORY_WORKOUTS || {},
    cardioByDate: window.HISTORY_CARDIO || {},

    init() {
      if (this.workoutsByDate[todayStr] || this.cardioByDate[todayStr]) {
        this.selectedDate = todayStr;
      }
    },

    toggleFilter(type) {
      if (this.filter === 'all') {
        this.filter = type;
      } else {
        // Clicking the other type (or the active type again) resets back to All
        this.filter = 'all';
      }
      this.showAllSessions = false;
    },

    get showWorkouts() {
      return this.filter === 'all' || this.filter === 'workout';
    },

    get showCardio() {
      return this.filter === 'all' || this.filter === 'cardio';
    },

    get isFocused() {
      return this.filter !== 'all' || this.search.trim().length > 0;
    },

    matchesSearch(item) {
      const q = this.search.trim().toLowerCase();
      if (!q) return true;
      const name = item.kind === 'workout' ? (item.title || '') : (item.activity_type || '');
      return name.toLowerCase().includes(q);
    },

    get monthLabel() {
      return new Date(this.year, this.month, 1).toLocaleString('en-US', { month: 'long', year: 'numeric' });
    },

    get monthPrefix() {
      return `${this.year}-${String(this.month + 1).padStart(2, '0')}`;
    },

    get sessionsHeading() {
      const noun = this.filter === 'workout' ? 'Workouts' : (this.filter === 'cardio' ? 'Cardio' : 'Sessions');
      return this.selectedDate ? `${noun} on ${this.selectedDate}` : `${noun} in ${this.monthLabel}`;
    },

    get cells() {
      const firstDay = new Date(this.year, this.month, 1);
      const daysInMonth = new Date(this.year, this.month + 1, 0).getDate();
      const startOffset = (firstDay.getDay() + 6) % 7;

      const list = [];
      for (let i = 0; i < startOffset; i++) {
        list.push({ empty: true, key: `empty-${i}` });
      }
      for (let day = 1; day <= daysInMonth; day++) {
        const dateStr = `${this.monthPrefix}-${String(day).padStart(2, '0')}`;
        list.push({
          empty: false,
          key: dateStr,
          day,
          dateStr,
          isToday: dateStr === todayStr,
          workouts: this.showWorkouts
            ? (this.workoutsByDate[dateStr] || []).filter((w) => this.matchesSearch(w))
            : [],
          cardio: this.showCardio
            ? (this.cardioByDate[dateStr] || []).filter((c) => this.matchesSearch(c))
            : [],
        });
      }
      return list;
    },

    get monthStats() {
      let workouts = 0;
      let cardio = 0;
      const activeSet = new Set();

      for (const [dateStr, list] of Object.entries(this.workoutsByDate)) {
        if (dateStr.startsWith(this.monthPrefix) && list.length > 0) {
          activeSet.add(dateStr);
          workouts += list.length;
        }
      }
      for (const [dateStr, list] of Object.entries(this.cardioByDate)) {
        if (dateStr.startsWith(this.monthPrefix) && list.length > 0) {
          activeSet.add(dateStr);
          cardio += list.length;
        }
      }
      return { workouts, cardio, activeDays: activeSet.size };
    },

    get displayedItems() {
      const items = [];
      if (this.selectedDate) {
        if (this.showWorkouts) items.push(...(this.workoutsByDate[this.selectedDate] || []));
        if (this.showCardio) items.push(...(this.cardioByDate[this.selectedDate] || []));
      } else {
        const dateSet = new Set();
        if (this.showWorkouts) {
          Object.keys(this.workoutsByDate)
            .filter((d) => d.startsWith(this.monthPrefix))
            .forEach((d) => dateSet.add(d));
        }
        if (this.showCardio) {
          Object.keys(this.cardioByDate)
            .filter((d) => d.startsWith(this.monthPrefix))
            .forEach((d) => dateSet.add(d));
        }
        for (const d of dateSet) {
          if (this.showWorkouts) items.push(...(this.workoutsByDate[d] || []));
          if (this.showCardio) items.push(...(this.cardioByDate[d] || []));
        }
      }
      return items
        .filter((item) => this.matchesSearch(item))
        .sort((a, b) => (b.sort_ts || '').localeCompare(a.sort_ts || ''));
    },

    get visibleItems() {
      if (this.selectedDate || this.showAllSessions) {
        return this.displayedItems;
      }
      return this.displayedItems.slice(0, DEFAULT_VISIBLE);
    },

    get canToggleExpand() {
      return !this.selectedDate && this.displayedItems.length > DEFAULT_VISIBLE;
    },

    get hiddenCount() {
      return Math.max(0, this.displayedItems.length - this.visibleItems.length);
    },

    selectDate(dateStr) {
      this.selectedDate = this.selectedDate === dateStr ? null : dateStr;
      this.showAllSessions = false;
    },

    prevMonth() {
      if (this.month === 0) {
        this.month = 11;
        this.year -= 1;
      } else {
        this.month -= 1;
      }
      this.selectedDate = null;
      this.showAllSessions = false;
    },

    nextMonth() {
      if (this.month === 11) {
        this.month = 0;
        this.year += 1;
      } else {
        this.month += 1;
      }
      this.selectedDate = null;
      this.showAllSessions = false;
    },

    goToday() {
      const d = new Date();
      this.year = d.getFullYear();
      this.month = d.getMonth();
      this.selectedDate = (this.workoutsByDate[todayStr] || this.cardioByDate[todayStr]) ? todayStr : null;
      this.showAllSessions = false;
    },
  };
};
