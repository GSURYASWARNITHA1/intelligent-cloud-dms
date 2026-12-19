/* ============================================================================
   IC-DMS Private Offline Vault (IndexedDB)
   - Strictly isolates cached documents by authenticated Supabase user_id.
   - Preserves original file Blobs and MIME types (PDF, DOCX, XLSX, XLS, PPTX, JPG, PNG, TXT).
   - Never stores private documents in shared Cache Storage or Downloads folder.
   ============================================================================ */

(function () {
  const DB_NAME = "ic_dms_offline_vault";
  const DB_VERSION = 1;
  const STORE_DOCS = "offline_documents";
  const DEFAULT_QUOTA_BYTES = Number(window.APP_OFFLINE_QUOTA_BYTES) || 500 * 1024 * 1024;
  const ACTIVE_USER_KEY = "ic_dms_active_user_id";

  let dbPromise = null;

  function openVault() {
    if (dbPromise) return dbPromise;
    dbPromise = new Promise((resolve, reject) => {
      if (!("indexedDB" in window)) {
        reject(new Error("Offline storage (IndexedDB) is not supported in this browser."));
        return;
      }
      const req = indexedDB.open(DB_NAME, DB_VERSION);
      req.onupgradeneeded = (event) => {
        const db = event.target.result;
        if (!db.objectStoreNames.contains(STORE_DOCS)) {
          const store = db.createObjectStore(STORE_DOCS, { keyPath: "composite_key" });
          store.createIndex("by_user", "user_id", { unique: false });
          store.createIndex("by_doc", "doc_id", { unique: false });
        }
      };
      req.onsuccess = () => resolve(req.result);
      req.onerror = () => reject(req.error || new Error("Failed to open IndexedDB offline vault."));
    });
    return dbPromise;
  }

  function makeKey(userId, docId) {
    return `${String(userId)}:${String(docId)}`;
  }

  async function listUserDocuments(userId) {
    if (!userId) return [];
    const db = await openVault();
    return new Promise((resolve, reject) => {
      const tx = db.transaction(STORE_DOCS, "readonly");
      const idx = tx.objectStore(STORE_DOCS).index("by_user");
      const req = idx.getAll(String(userId));
      req.onsuccess = () => {
        const rows = (req.result || []).map((row) => ({
          ...row,
          // Avoid cloning giant blobs into lists when only metadata is needed
          has_blob: Boolean(row.blob),
        }));
        rows.sort((a, b) => new Date(b.cached_at || 0) - new Date(a.cached_at || 0));
        resolve(rows);
      };
      req.onerror = () => reject(req.error || new Error("Could not read offline documents."));
    });
  }

  async function getDocument(userId, docId) {
    if (!userId || !docId) return null;
    const db = await openVault();
    return new Promise((resolve, reject) => {
      const tx = db.transaction(STORE_DOCS, "readonly");
      const req = tx.objectStore(STORE_DOCS).get(makeKey(userId, docId));
      req.onsuccess = () => {
        const row = req.result || null;
        if (row && row.user_id !== String(userId)) {
          resolve(null);
          return;
        }
        resolve(row);
      };
      req.onerror = () => reject(req.error || new Error("Could not retrieve cached document."));
    });
  }

  async function getStorageUsage(userId) {
    const docs = await listUserDocuments(userId);
    const usedBytes = docs.reduce((sum, d) => sum + (Number(d.file_size) || 0), 0);
    const quotaBytes = DEFAULT_QUOTA_BYTES;
    const remainingBytes = Math.max(0, quotaBytes - usedBytes);
    const percentUsed = Math.min(100, Math.round((usedBytes / quotaBytes) * 100));

    let browserEstimate = null;
    if (navigator.storage && typeof navigator.storage.estimate === "function") {
      try {
        browserEstimate = await navigator.storage.estimate();
      } catch (_err) {
        browserEstimate = null;
      }
    }

    return {
      quotaBytes,
      usedBytes,
      remainingBytes,
      percentUsed,
      count: docs.length,
      documents: docs,
      browserEstimate,
    };
  }

  async function saveDocument(userId, meta, blob) {
    if (!userId) throw new Error("You must be signed in to cache private documents offline.");
    if (!meta || !meta.id) throw new Error("Invalid document metadata.");
    if (!(blob instanceof Blob)) throw new Error("Invalid document binary data.");

    const fileSize = blob.size || Number(meta.file_size) || 0;
    const usage = await getStorageUsage(userId);
    const existing = await getDocument(userId, meta.id);
    const reclaimed = existing ? Number(existing.file_size) || 0 : 0;
    const projected = usage.usedBytes - reclaimed + fileSize;

    if (projected > usage.quotaBytes) {
      const remaining = usage.remainingBytes + reclaimed;
      const err = new Error(
        `Offline quota exceeded. This file requires ${formatBytes(fileSize)}, ` +
          `but only ${formatBytes(remaining)} remains of your ${formatBytes(usage.quotaBytes)} offline quota. ` +
          `Remove offline access from another document to free space.`
      );
      err.code = "OFFLINE_QUOTA_EXCEEDED";
      throw err;
    }

    const record = {
      composite_key: makeKey(userId, meta.id),
      user_id: String(userId),
      doc_id: String(meta.id),
      filename: meta.filename || "document",
      mime_type: meta.mime_type || blob.type || "application/octet-stream",
      file_size: fileSize,
      category: meta.category || "Other Documents",
      summary: meta.summary || "",
      version: Number(meta.current_version || meta.version || 1),
      checksum_sha256: meta.checksum_sha256 || "",
      sync_status: "available_offline",
      cloud_version: Number(meta.current_version || meta.version || 1),
      cloud_checksum: meta.checksum_sha256 || "",
      cached_at: new Date().toISOString(),
      updated_at: meta.updated_at || new Date().toISOString(),
      blob,
    };

    const db = await openVault();
    return new Promise((resolve, reject) => {
      const tx = db.transaction(STORE_DOCS, "readwrite");
      const req = tx.objectStore(STORE_DOCS).put(record);
      req.onsuccess = () => resolve(record);
      req.onerror = () => {
        const error = req.error;
        if (error && error.name === "QuotaExceededError") {
          const friendly = new Error(
            "Your browser storage is full (QuotaExceededError). Free space on your device or remove offline documents."
          );
          friendly.code = "BROWSER_QUOTA_EXCEEDED";
          reject(friendly);
        } else {
          reject(error || new Error("Failed to save document for offline access."));
        }
      };
    });
  }

  async function removeDocument(userId, docId) {
    if (!userId || !docId) return;
    const db = await openVault();
    return new Promise((resolve, reject) => {
      const tx = db.transaction(STORE_DOCS, "readwrite");
      const req = tx.objectStore(STORE_DOCS).delete(makeKey(userId, docId));
      req.onsuccess = () => resolve(true);
      req.onerror = () => reject(req.error || new Error("Failed to remove offline copy."));
    });
  }

  async function updateSyncStatus(userId, docId, updates) {
    const existing = await getDocument(userId, docId);
    if (!existing) return null;
    const next = { ...existing, ...updates };
    const db = await openVault();
    return new Promise((resolve, reject) => {
      const tx = db.transaction(STORE_DOCS, "readwrite");
      const req = tx.objectStore(STORE_DOCS).put(next);
      req.onsuccess = () => resolve(next);
      req.onerror = () => reject(req.error || new Error("Failed to update sync status."));
    });
  }

  async function clearUserVault(userId) {
    if (!userId) return;
    const db = await openVault();
    return new Promise((resolve, reject) => {
      const tx = db.transaction(STORE_DOCS, "readwrite");
      const store = tx.objectStore(STORE_DOCS);
      const idx = store.index("by_user");
      const req = idx.getAllKeys(String(userId));
      req.onsuccess = () => {
        const keys = req.result || [];
        keys.forEach((k) => store.delete(k));
        tx.oncomplete = () => resolve(keys.length);
      };
      req.onerror = () => reject(req.error || new Error("Failed to clear user offline vault."));
    });
  }

  async function purgeOtherUsers(currentUserId) {
    if (!currentUserId) return 0;
    const db = await openVault();
    return new Promise((resolve, reject) => {
      const tx = db.transaction(STORE_DOCS, "readwrite");
      const store = tx.objectStore(STORE_DOCS);
      const req = store.getAll();
      req.onsuccess = () => {
        const rows = req.result || [];
        let removed = 0;
        rows.forEach((row) => {
          if (row.user_id !== String(currentUserId)) {
            store.delete(row.composite_key);
            removed += 1;
          }
        });
        tx.oncomplete = () => resolve(removed);
      };
      req.onerror = () => reject(req.error || new Error("Failed to isolate offline vault."));
    });
  }

  async function enforceAccountIsolation(currentUserId) {
    if (!currentUserId) return;
    try {
      const previous = localStorage.getItem(ACTIVE_USER_KEY);
      if (previous && previous !== String(currentUserId)) {
        await clearUserVault(previous);
      }
      await purgeOtherUsers(currentUserId);
      localStorage.setItem(ACTIVE_USER_KEY, String(currentUserId));
    } catch (_err) {
      // Ignore storage errors silently
    }
  }

  function clearActiveUserMarker() {
    try {
      localStorage.removeItem(ACTIVE_USER_KEY);
    } catch (_err) {
      // Ignore
    }
  }

  window.OfflineVault = {
    DEFAULT_QUOTA_BYTES,
    listUserDocuments,
    getDocument,
    getStorageUsage,
    saveDocument,
    removeDocument,
    updateSyncStatus,
    clearUserVault,
    purgeOtherUsers,
    enforceAccountIsolation,
    clearActiveUserMarker,
  };
})();
