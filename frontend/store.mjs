const DB_NAME = 'scard-local-v1';
let connection;
export function openStore() {
  // Share one pending open across the two startup reads, and allow retry after failure.
  if (connection) return connection;
  connection = new Promise((resolve, reject) => {
    const req = indexedDB.open(DB_NAME, 1);
    let failed = false;
    req.onupgradeneeded = () => {
      req.result.createObjectStore('quarantine', { keyPath: 'id' });
      req.result.createObjectStore('corrections', { keyPath: 'text' });
    };
    req.onsuccess = () => {
      const db = req.result;
      if (failed) { db.close(); return; }
      db.onversionchange = () => { db.close(); connection = undefined; };
      resolve(db);
    };
    req.onerror = () => reject(new Error('Browser storage is unavailable. Message checks can still run.'));
    req.onblocked = () => {
      failed = true;
      reject(new Error('Close other S-Card tabs and try again.'));
    };
  }).catch(error => { connection = undefined; throw error; });
  return connection;
}
async function operation(name, mode, action) {
  const db = await openStore();
  return new Promise((resolve, reject) => {
    const tx = db.transaction(name, mode);
    const req = action(tx.objectStore(name));
    let result;
    req.onsuccess = () => { result = req.result; };
    tx.oncomplete = () => resolve(result);
    tx.onerror = () => reject(new Error('Could not save browser data. Check local storage permissions.'));
    tx.onabort = () => reject(new Error('Browser storage operation was cancelled.'));
  });
}
export const savedMessages = () => operation('quarantine','readonly',s=>s.getAll());
export const savedCorrections = () => operation('corrections','readonly',s=>s.getAll());
export const quarantine = item => operation('quarantine','readwrite',s=>s.put(item));
export const restore = id => operation('quarantine','readwrite',s=>s.delete(id));
export const correct = item => operation('corrections','readwrite',s=>s.put(item));
export const forgetCorrection = text => operation('corrections','readwrite',s=>s.delete(text));
export async function clearAll() {
  const db = await openStore();
  // One transaction prevents deleting messages while leaving their corrections behind.
  await new Promise((resolve, reject) => {
    const tx = db.transaction(['quarantine', 'corrections'], 'readwrite');
    tx.oncomplete = () => resolve();
    tx.onerror = tx.onabort = () => reject(new Error('Could not clear saved messages and corrections. Your saved records were retained.'));
    try {
      tx.objectStore('quarantine').clear();
      tx.objectStore('corrections').clear();
    } catch (error) {
      tx.abort();
      reject(error);
    }
  });
  // localStorage is a separate storage system; report a failed preference reset
  // without pretending the committed IndexedDB deletion also failed.
  let preferencesCleared = true;
  try { localStorage.removeItem('scard-profile'); }
  catch { preferencesCleared = false; }
  return { preferencesCleared };
}
