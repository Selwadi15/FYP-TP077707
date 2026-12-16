// The waiting list of photos that could not be sent (IndexedDB). This is the same store the app has always used:
// database "wildlife", store "queue", entries {blob, gps_approved, lat, lon, created}. Photos queued by an older
// version of the app are still found and sent. Version 2 adds the "history" store: the last identified photos, kept on this
// device only (see history.js). A history entry never holds a location.

let dbPromise = null;

function openDb() {
  if (!dbPromise) {
    dbPromise = new Promise((resolve, reject) => {
      const req = indexedDB.open("wildlife", 2);
      req.onupgradeneeded = () => {
        const db = req.result;
        if (!db.objectStoreNames.contains("queue")) db.createObjectStore("queue", { keyPath: "id", autoIncrement: true });
        if (!db.objectStoreNames.contains("history")) db.createObjectStore("history", { keyPath: "id", autoIncrement: true });
      };
      req.onsuccess = () => {
        req.result.onversionchange = () => req.result.close();
        resolve(req.result);
      };
      req.onerror = () => reject(req.error);
      req.onblocked = () => reject(new Error("the database is open in another tab"));
    });
    dbPromise.catch(() => { dbPromise = null; });
  }
  return dbPromise;
}

async function store(name, mode, fn) {
  const db = await openDb();
  return new Promise((resolve, reject) => {
    const tx = db.transaction(name, mode);
    const result = fn(tx.objectStore(name));
    tx.oncomplete = () => resolve(result && "result" in result ? result.result : undefined);
    tx.onerror = () => reject(tx.error);
  });
}

export const queueAdd = (entry) => store("queue", "readwrite", (s) => s.add(entry));
export const queueDelete = (id) => store("queue", "readwrite", (s) => s.delete(id));
export const queueAll = () => store("queue", "readonly", (s) => s.getAll());

// history: newest last in the store, at most `max` entries; the oldest are removed when a new one is added
export const HISTORY_MAX = 30;

export async function historyAdd(entry, max = HISTORY_MAX) {
  const db = await openDb();
  return new Promise((resolve, reject) => {
    const tx = db.transaction("history", "readwrite");
    const s = tx.objectStore("history");
    s.add(entry);
    const keys = s.getAllKeys();
    keys.onsuccess = () => {
      const extra = keys.result.length - max;
      for (let i = 0; i < extra; i += 1) s.delete(keys.result[i]);       // keys are in ascending order: oldest first
    };
    tx.oncomplete = () => resolve();
    tx.onerror = () => reject(tx.error);
    tx.onabort = () => reject(tx.error || new Error("history save aborted"));      // a full disk (quota) aborts the transaction
  });
}
export const historyAll = () => store("history", "readonly", (s) => s.getAll());
export const historyClear = () => store("history", "readwrite", (s) => s.clear());
