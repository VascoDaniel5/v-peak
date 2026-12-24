/* ==========================================================================
   Exercise Library Interactive Search, Filter & Sort Controller
   ========================================================================== */

window.exerciseLibrary = function exerciseLibrary() {
  const allGroups = window.EXERCISE_GROUPS || [];
  const initState = window.EXERCISE_INITIAL_STATE || {};

  return {
    allGroups,
    search: initState.search || '',
    muscle: initState.muscle || '',
    machineType: initState.machineType || '',
    machineMake: initState.machineMake || '',
    sort: initState.sort || 'newest',
    filtersOpen: window.innerWidth >= 640 || Boolean(
      initState.muscle || initState.machineType || initState.machineMake || (initState.sort && initState.sort !== 'newest')
    ),

    init() {
      const sync = () => this.syncUrl();
      this.$watch('search', sync);
      this.$watch('muscle', sync);
      this.$watch('machineType', sync);
      this.$watch('machineMake', sync);
      this.$watch('sort', sync);
    },

    syncUrl() {
      const url = new URL(window.location.href);
      const params = {
        search: this.search.trim(),
        muscle: this.muscle,
        machine_type: this.machineType,
        machine_make: this.machineMake,
        sort: this.sort !== 'newest' ? this.sort : '',
      };
      for (const [k, v] of Object.entries(params)) {
        if (v) url.searchParams.set(k, v);
        else url.searchParams.delete(k);
      }
      window.history.replaceState(null, '', url.toString());
    },

    get activeFilterCount() {
      let count = 0;
      if (this.muscle) count += 1;
      if (this.machineType) count += 1;
      if (this.machineMake) count += 1;
      return count;
    },

    get hasActiveCriteria() {
      return Boolean(
        this.search.trim() ||
        this.muscle ||
        this.machineType ||
        this.machineMake ||
        this.sort !== 'newest'
      );
    },

    resetFilters() {
      this.search = '';
      this.muscle = '';
      this.machineType = '';
      this.machineMake = '';
      this.sort = 'newest';
    },

    get filteredGroups() {
      const q = this.search.trim().toLowerCase();
      const muscle = this.muscle;
      const mType = this.machineType;
      const mMake = this.machineMake.toLowerCase();

      const filtered = this.allGroups.filter((g) => {
        if (q) {
          const hay = [
            g.name,
            g.muscle_group,
            g.complementary_muscles,
            ...(g.machine_types || []),
            ...(g.machine_makes || []),
          ]
            .join(' ')
            .toLowerCase();
          if (!hay.includes(q)) return false;
        }
        if (muscle && g.muscle_group !== muscle) return false;
        if (mType && !(g.machine_types || []).includes(mType)) return false;
        if (mMake && !(g.machine_makes || []).some((m) => m.toLowerCase() === mMake)) return false;
        return true;
      });

      const byNameAsc = (a, b) => a.name.localeCompare(b.name, undefined, { sensitivity: 'base' });
      const byMuscleAsc = (a, b) =>
        (a.muscle_group || '').localeCompare(b.muscle_group || '', undefined, { sensitivity: 'base' }) ||
        byNameAsc(a, b);

      return filtered.slice().sort((a, b) => {
        switch (this.sort) {
          case 'oldest':
            return (a.earliest_created_ts || '').localeCompare(b.earliest_created_ts || '');
          case 'name_asc':
            return byNameAsc(a, b);
          case 'name_desc':
            return byNameAsc(b, a);
          case 'muscle_asc':
            return byMuscleAsc(a, b);
          case 'muscle_desc':
            return (
              (b.muscle_group || '').localeCompare(a.muscle_group || '', undefined, { sensitivity: 'base' }) ||
              byNameAsc(a, b)
            );
          case 'newest':
          default:
            return (b.latest_created_ts || '').localeCompare(a.latest_created_ts || '');
        }
      });
    },
  };
};
