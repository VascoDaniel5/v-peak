/* ==========================================================================
   Workout Detail & Set Logger Alpine Controllers
   ========================================================================== */

window.workoutPage = function workoutPage(initialEditMode) {
  return {
    editMode: Boolean(initialEditMode),
    showFinishModal: false,
    showCardioModal: false,
    cardioActivity: 'Treadmill',
    localNow() {
      return window.vpLocalNow();
    },
  };
};

window.exerciseCard = function exerciseCard(weId) {
  return {
    expanded: false,
    saving: false,
    sets: (window.WORKOUT_SETS && window.WORKOUT_SETS[weId]) || [],
    editId: null,
    editForm: { weight: '', reps: '', set_type: 'Failure', cluster_reps: '' },
    newSet: { weight: '', reps: '', set_type: 'Failure', numClusters: 2, clusterReps: ['', ''] },

    syncClusters() {
      const count = Math.max(2, Math.min(10, parseInt(this.newSet.numClusters, 10) || 2));
      while (this.newSet.clusterReps.length < count) this.newSet.clusterReps.push('');
      while (this.newSet.clusterReps.length > count) this.newSet.clusterReps.pop();
    },

    async logSet() {
      this.saving = true;
      try {
        const res = await fetch(`/api/workout-exercises/${weId}/sets`, {
          method: 'POST',
          headers: { 'Content-Type': 'application/json' },
          body: JSON.stringify({
            weight: this.newSet.weight,
            reps: this.newSet.reps,
            set_type: this.newSet.set_type,
            cluster_reps: this.newSet.clusterReps,
          }),
        });
        if (res.ok) {
          const created = await res.json();
          this.sets.push(created);
          this.newSet.reps = '';
          this.newSet.clusterReps = this.newSet.clusterReps.map(() => '');
        }
      } finally {
        this.saving = false;
      }
    },

    startEdit(s) {
      this.editId = s.id;
      this.editForm = {
        weight: s.weight,
        reps: s.reps,
        set_type: s.set_type,
        cluster_reps: s.cluster_reps || '',
      };
    },

    async saveEdit(setId) {
      const res = await fetch(`/api/sets/${setId}/edit`, {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify(this.editForm),
      });
      if (res.ok) {
        const updated = await res.json();
        const idx = this.sets.findIndex((item) => item.id === setId);
        if (idx !== -1) this.sets.splice(idx, 1, updated);
        this.editId = null;
      }
    },

    async deleteSet(setId) {
      const res = await fetch(`/api/sets/${setId}`, { method: 'DELETE' });
      if (res.ok) {
        const data = await res.json();
        this.sets = data.sets;
      }
    },
  };
};
