/* ==========================================================================
   V-Peak Offline Storage (IndexedDB), Auto-Sync & Offline Gym Logger
   ========================================================================== */

window.vpOffline = (function () {
  const DB_NAME = 'vpeak_offline_db';
  const DB_VERSION = 1;

  function openDb() {
    return new Promise((resolve, reject) => {
      const req = indexedDB.open(DB_NAME, DB_VERSION);
      req.onupgradeneeded = () => {
        const db = req.result;
        if (!db.objectStoreNames.contains('meta')) {
          db.createObjectStore('meta', { keyPath: 'key' });
        }
        if (!db.objectStoreNames.contains('pending_workouts')) {
          db.createObjectStore('pending_workouts', { keyPath: 'client_sync_id' });
        }
        if (!db.objectStoreNames.contains('pending_cardio')) {
          db.createObjectStore('pending_cardio', { keyPath: 'client_sync_id' });
        }
      };
      req.onsuccess = () => resolve(req.result);
      req.onerror = () => reject(req.error);
    });
  }

  async function put(store, value) {
    const db = await openDb();
    return new Promise((resolve, reject) => {
      const tx = db.transaction(store, 'readwrite');
      tx.objectStore(store).put(value);
      tx.oncomplete = () => resolve();
      tx.onerror = () => reject(tx.error);
    });
  }

  async function get(store, key) {
    const db = await openDb();
    return new Promise((resolve, reject) => {
      const tx = db.transaction(store, 'readonly');
      const req = tx.objectStore(store).get(key);
      req.onsuccess = () => resolve(req.result || null);
      req.onerror = () => reject(req.error);
    });
  }

  async function getAll(store) {
    const db = await openDb();
    return new Promise((resolve, reject) => {
      const tx = db.transaction(store, 'readonly');
      const req = tx.objectStore(store).getAll();
      req.onsuccess = () => resolve(req.result || []);
      req.onerror = () => reject(req.error);
    });
  }

  async function del(store, key) {
    const db = await openDb();
    return new Promise((resolve, reject) => {
      const tx = db.transaction(store, 'readwrite');
      tx.objectStore(store).delete(key);
      tx.oncomplete = () => resolve();
      tx.onerror = () => reject(tx.error);
    });
  }

  function uuid() {
    if (window.crypto && crypto.randomUUID) return crypto.randomUUID();
    return 'vp-' + Date.now() + '-' + Math.random().toString(36).slice(2, 10);
  }

  async function refreshBootstrapCache() {
    try {
      const res = await fetch('/api/offline/bootstrap', { credentials: 'same-origin' });
      if (!res.ok) return;
      const data = await res.json();
      await put('meta', { key: 'bootstrap', data, updated_at: Date.now() });
    } catch (_) {
      // Offline — ignore
    }
  }

  async function getBootstrapCache() {
    const rec = await get('meta', 'bootstrap');
    return rec ? rec.data : {
      exercises: [],
      muscle_groups: ['Chest', 'Back', 'Legs', 'Bicep', 'Tricep', 'Shoulders', 'Abdomen'],
      machine_types: ['Discs', 'Bricks', 'Bodyweight', 'Free Weight', 'Cable'],
      cardio_activities: ['Treadmill', 'Run', 'Walk', 'Cycling', 'Stairmaster', 'Rowing', 'Other'],
    };
  }

  async function getPendingCounts() {
    const [workouts, cardio] = await Promise.all([
      getAll('pending_workouts'),
      getAll('pending_cardio'),
    ]);
    return { workouts, cardio, total: workouts.length + cardio.length };
  }

  async function syncPending() {
    const { workouts, cardio, total } = await getPendingCounts();
    if (total === 0) return { ok: true, synced: 0 };

    try {
      const health = await fetch('/health', { cache: 'no-store' });
      if (!health.ok) return { ok: false, reason: 'offline' };

      const res = await fetch('/api/sync', {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        credentials: 'same-origin',
        body: JSON.stringify({ workouts, cardio }),
      });

      if (res.status === 401) {
        return { ok: false, reason: 'auth' };
      }
      if (!res.ok) {
        return { ok: false, reason: 'error' };
      }

      const result = await res.json();
      for (const id of result.synced_workout_ids || []) {
        await del('pending_workouts', id);
      }
      for (const id of result.synced_cardio_ids || []) {
        await del('pending_cardio', id);
      }

      const syncedCount = (result.synced_workout_ids || []).length + (result.synced_cardio_ids || []).length;
      return { ok: true, synced: syncedCount };
    } catch (_) {
      return { ok: false, reason: 'offline' };
    }
  }

  async function updateGlobalSyncBanner() {
    const banner = document.getElementById('vp-sync-banner');
    if (!banner) return;
    const { workouts, cardio, total } = await getPendingCounts();
    if (total === 0) {
      banner.style.display = 'none';
      return;
    }

    const parts = [];
    if (workouts.length) parts.push(`${workouts.length} workout${workouts.length > 1 ? 's' : ''}`);
    if (cardio.length) parts.push(`${cardio.length} cardio`);

    banner.style.display = 'flex';
    banner.innerHTML = `
      <span><strong>Offline queue:</strong> ${parts.join(' &amp; ')} waiting to sync.</span>
      <button type="button" class="btn btn-accent btn-sm" id="vp-sync-now-btn">Sync Now</button>
    `;

    const btn = document.getElementById('vp-sync-now-btn');
    if (btn) {
      btn.addEventListener('click', async () => {
        btn.disabled = true;
        btn.textContent = 'Syncing...';
        const res = await syncPending();
        if (res.ok && res.synced > 0) {
          window.location.reload();
        } else if (res.reason === 'auth') {
          window.location.href = '/login';
        } else {
          btn.disabled = false;
          btn.textContent = 'Retry Sync';
        }
      });
    }
  }

  // Register SW + silently refresh exercise cache + auto-sync when online
  function initGlobal() {
    if ('serviceWorker' in navigator) {
      navigator.serviceWorker.register('/sw.js', { scope: '/' }).catch(() => {});
    }

    if (window.location.pathname !== '/offline') {
      refreshBootstrapCache();
      syncPending().then((res) => {
        if (res.ok && res.synced > 0) {
          window.location.reload();
        } else {
          updateGlobalSyncBanner();
        }
      });
    }
  }

  if (document.readyState === 'loading') {
    document.addEventListener('DOMContentLoaded', initGlobal);
  } else {
    initGlobal();
  }

  return {
    put,
    get,
    getAll,
    del,
    uuid,
    getBootstrapCache,
    getPendingCounts,
    syncPending,
  };
})();

/* ==========================================================================
   Offline Page Alpine Controller (/offline)
   ========================================================================== */

window.offlineLogger = function offlineLogger() {
  return {
    tab: 'workout',
    exercises: [],
    muscleGroups: ['Chest', 'Back', 'Legs', 'Bicep', 'Tricep', 'Shoulders', 'Abdomen'],
    machineTypes: ['Discs', 'Bricks', 'Bodyweight', 'Free Weight', 'Cable'],
    cardioActivities: ['Treadmill', 'Run', 'Walk', 'Cycling', 'Stairmaster', 'Rowing', 'Other'],

    draft: null,
    startForm: { title: '', location: '' },
    selectedExerciseId: '',
    showNewExercise: false,
    newEx: { name: '', muscle_group: 'Chest', complementary_muscles: '', machine_type: 'Discs', machine_make: '' },
    finishForm: { duration_minutes: '', bodyweight: '', bpm_avg: '', bpm_high: '', notes: '' },
    showFinishModal: false,

    cardioForm: {
      activity_type: 'Treadmill',
      started_at: '',
      duration_minutes: '',
      distance_km: '',
      bpm_avg: '',
      bpm_high: '',
      notes: '',
    },

    pendingWorkouts: [],
    pendingCardio: [],
    syncing: false,
    statusMessage: '',

    async init() {
      const boot = await window.vpOffline.getBootstrapCache();
      this.exercises = boot.exercises || [];
      if (boot.muscle_groups?.length) this.muscleGroups = boot.muscle_groups;
      if (boot.machine_types?.length) this.machineTypes = boot.machine_types;
      if (boot.cardio_activities?.length) this.cardioActivities = boot.cardio_activities;

      const savedDraft = await window.vpOffline.get('meta', 'active_draft');
      if (savedDraft && savedDraft.data) {
        this.draft = savedDraft.data;
      }

      this.cardioForm.started_at = window.vpLocalNow();
      await this.loadPending();
    },

    async saveDraft() {
      await window.vpOffline.put('meta', { key: 'active_draft', data: JSON.parse(JSON.stringify(this.draft)) });
    },

    async loadPending() {
      const { workouts, cardio } = await window.vpOffline.getPendingCounts();
      this.pendingWorkouts = workouts;
      this.pendingCardio = cardio;
    },

    async startWorkout() {
      if (!this.startForm.title.trim()) return;
      this.draft = {
        client_sync_id: window.vpOffline.uuid(),
        title: this.startForm.title.trim(),
        location: this.startForm.location.trim() || 'My Gym',
        started_at: window.vpLocalNow(),
        started_ts: Date.now(),
        exercises: [],
      };
      this.startForm = { title: '', location: '' };
      await this.saveDraft();
    },

    async addExistingExercise() {
      if (!this.selectedExerciseId || !this.draft) return;
      const ex = this.exercises.find((e) => String(e.id) === String(this.selectedExerciseId));
      if (!ex) return;
      this.draft.exercises.push({
        uid: window.vpOffline.uuid(),
        exercise_id: ex.id,
        name: ex.name,
        muscle_group: ex.muscle_group,
        complementary_muscles: ex.complementary_muscles || '',
        machine_type: ex.machine_type,
        machine_make: ex.machine_make || '',
        expanded: true,
        sets: [],
        newSet: { weight: '', reps: '', set_type: 'Failure', numClusters: 2, clusterReps: ['', ''] },
      });
      this.selectedExerciseId = '';
      await this.saveDraft();
    },

    async createAndAddExercise() {
      if (!this.newEx.name.trim() || !this.draft) return;
      this.draft.exercises.push({
        uid: window.vpOffline.uuid(),
        exercise_id: null,
        name: this.newEx.name.trim(),
        muscle_group: this.newEx.muscle_group,
        complementary_muscles: this.newEx.complementary_muscles.trim(),
        machine_type: this.newEx.machine_type,
        machine_make: this.newEx.machine_make.trim(),
        expanded: true,
        sets: [],
        newSet: { weight: '', reps: '', set_type: 'Failure', numClusters: 2, clusterReps: ['', ''] },
      });
      this.newEx = { name: '', muscle_group: 'Chest', complementary_muscles: '', machine_type: 'Discs', machine_make: '' };
      this.showNewExercise = false;
      await this.saveDraft();
    },

    syncClusters(ex) {
      const count = Math.max(2, Math.min(10, parseInt(ex.newSet.numClusters, 10) || 2));
      while (ex.newSet.clusterReps.length < count) ex.newSet.clusterReps.push('');
      while (ex.newSet.clusterReps.length > count) ex.newSet.clusterReps.pop();
    },

    async logSet(ex) {
      const weight = parseFloat(String(ex.newSet.weight).replace(',', '.')) || 0;
      const setType = ex.newSet.set_type || 'Failure';
      let reps = 0;
      let clusterReps = [];

      if (setType === 'Cluster') {
        clusterReps = ex.newSet.clusterReps.map((v) => String(v).trim()).filter((v) => /^\d+$/.test(v));
        reps = clusterReps.reduce((acc, v) => acc + parseInt(v, 10), 0);
      } else {
        reps = parseInt(ex.newSet.reps, 10) || 0;
      }

      ex.sets.push({
        uid: window.vpOffline.uuid(),
        set_number: ex.sets.length + 1,
        weight,
        reps,
        set_type: setType,
        cluster_reps: clusterReps,
      });

      ex.newSet.reps = '';
      ex.newSet.clusterReps = ex.newSet.clusterReps.map(() => '');
      await this.saveDraft();
    },

    async deleteSet(ex, uid) {
      ex.sets = ex.sets.filter((s) => s.uid !== uid).map((s, idx) => ({ ...s, set_number: idx + 1 }));
      await this.saveDraft();
    },

    openFinish() {
      const elapsed = Math.max(1, Math.round((Date.now() - (this.draft.started_ts || Date.now())) / 60000));
      this.finishForm = { duration_minutes: String(elapsed), bodyweight: '', bpm_avg: '', bpm_high: '', notes: '' };
      this.showFinishModal = true;
    },

    async completeWorkout() {
      const finished = {
        client_sync_id: this.draft.client_sync_id,
        title: this.draft.title,
        location: this.draft.location,
        started_at: this.draft.started_at,
        duration_minutes: parseInt(this.finishForm.duration_minutes, 10) || 60,
        bodyweight: this.finishForm.bodyweight,
        bpm_avg: this.finishForm.bpm_avg,
        bpm_high: this.finishForm.bpm_high,
        notes: this.finishForm.notes,
        exercises: this.draft.exercises.map((ex) => ({
          exercise_id: ex.exercise_id,
          name: ex.name,
          muscle_group: ex.muscle_group,
          complementary_muscles: ex.complementary_muscles,
          machine_type: ex.machine_type,
          machine_make: ex.machine_make,
          sets: ex.sets.map((s) => ({
            weight: s.weight,
            reps: s.reps,
            set_type: s.set_type,
            cluster_reps: s.cluster_reps,
          })),
        })),
      };

      await window.vpOffline.put('pending_workouts', finished);
      await window.vpOffline.del('meta', 'active_draft');
      this.draft = null;
      this.showFinishModal = false;
      this.statusMessage = 'Workout saved locally on your iPhone. It will sync once your PC is online.';
      await this.loadPending();
    },

    async discardDraft() {
      if (!confirm('Discard this offline workout draft?')) return;
      await window.vpOffline.del('meta', 'active_draft');
      this.draft = null;
    },

    async deletePendingWorkout(id) {
      if (!confirm('Remove this unsynced workout from your device?')) return;
      await window.vpOffline.del('pending_workouts', id);
      await this.loadPending();
    },

    async deletePendingCardio(id) {
      if (!confirm('Remove this unsynced cardio session from your device?')) return;
      await window.vpOffline.del('pending_cardio', id);
      await this.loadPending();
    },

    async saveOfflineCardio() {
      const record = {
        client_sync_id: window.vpOffline.uuid(),
        activity_type: this.cardioForm.activity_type,
        started_at: this.cardioForm.started_at || window.vpLocalNow(),
        duration_minutes: parseInt(this.cardioForm.duration_minutes, 10) || 1,
        distance_km: parseFloat(String(this.cardioForm.distance_km).replace(',', '.')) || 0,
        bpm_avg: this.cardioForm.bpm_avg,
        bpm_high: this.cardioForm.bpm_high,
        notes: this.cardioForm.notes,
      };
      await window.vpOffline.put('pending_cardio', record);
      this.cardioForm = {
        activity_type: this.cardioForm.activity_type,
        started_at: window.vpLocalNow(),
        duration_minutes: '',
        distance_km: '',
        bpm_avg: '',
        bpm_high: '',
        notes: '',
      };
      this.statusMessage = 'Cardio session saved locally. Ready to sync when your PC is online.';
      await this.loadPending();
    },

    async trySyncNow() {
      this.syncing = true;
      this.statusMessage = '';
      try {
        const res = await window.vpOffline.syncPending();
        if (res.ok && res.synced > 0) {
          this.statusMessage = `Synced ${res.synced} item${res.synced > 1 ? 's' : ''} to V-Peak!`;
          await this.loadPending();
        } else if (res.ok && res.synced === 0) {
          window.location.href = '/';
        } else if (res.reason === 'auth') {
          this.statusMessage = 'PC is online! Redirecting to sign in so your data can sync...';
          setTimeout(() => { window.location.href = '/login'; }, 900);
        } else {
          this.statusMessage = 'PC is still unreachable. Your logs remain safely saved on this device.';
        }
      } finally {
        this.syncing = false;
      }
    },
  };
};
