/* ==========================================================================
   Activity History Calendar Alpine Controller
   ========================================================================== */

window.historyCalendar = function historyCalendar() {
  const now = new Date();
  const todayStr = `${now.getFullYear()}-${String(now.getMonth() + 1).padStart(2, '0')}-${String(now.getDate()).padStart(2, '0')}`;

  return {
    year: now.getFullYear(),
    month: now.getMonth(),
    selectedDate: null,
    workoutsByDate: window.HISTORY_WORKOUTS || {},
    cardioByDate: window.HISTORY_CARDIO || {},

    init() {
      if (this.workoutsByDate[todayStr] || this.cardioByDate[todayStr]) {
        this.selectedDate = todayStr;
      }
    },

    get monthLabel() {
      return new Date(this.year, this.month, 1).toLocaleString('en-US', { month: 'long', year: 'numeric' });
    },

    get monthPrefix() {
      return `${this.year}-${String(this.month + 1).padStart(2, '0')}`;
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
          workouts: this.workoutsByDate[dateStr] || [],
          cardio: this.cardioByDate[dateStr] || [],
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
        items.push(...(this.workoutsByDate[this.selectedDate] || []));
        items.push(...(this.cardioByDate[this.selectedDate] || []));
      } else {
        const dateSet = new Set([
          ...Object.keys(this.workoutsByDate).filter((d) => d.startsWith(this.monthPrefix)),
          ...Object.keys(this.cardioByDate).filter((d) => d.startsWith(this.monthPrefix)),
        ]);
        for (const d of dateSet) {
          items.push(...(this.workoutsByDate[d] || []));
          items.push(...(this.cardioByDate[d] || []));
        }
      }
      return items.sort((a, b) => (b.sort_ts || '').localeCompare(a.sort_ts || ''));
    },

    selectDate(dateStr) {
      this.selectedDate = this.selectedDate === dateStr ? null : dateStr;
    },

    prevMonth() {
      if (this.month === 0) {
        this.month = 11;
        this.year -= 1;
      } else {
        this.month -= 1;
      }
      this.selectedDate = null;
    },

    nextMonth() {
      if (this.month === 11) {
        this.month = 0;
        this.year += 1;
      } else {
        this.month += 1;
      }
      this.selectedDate = null;
    },

    goToday() {
      const d = new Date();
      this.year = d.getFullYear();
      this.month = d.getMonth();
      this.selectedDate = (this.workoutsByDate[todayStr] || this.cardioByDate[todayStr]) ? todayStr : null;
    },
  };
};
