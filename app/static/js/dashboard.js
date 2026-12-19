/* Main Dashboard Controller for Intelligent Cloud DMS */

document.addEventListener("DOMContentLoaded", () => {
  const state = {
    userId: String(window.APP_USER_ID || ""),
    accessMode: navigator.onLine ? "online" : "offline",
    isOnline: navigator.onLine,
    documents: [],
    offlineDocs: [],
    offlineMap: new Map(), // docId -> offline metadata
    offlineUsage: {
      quotaBytes: Number(window.APP_OFFLINE_QUOTA_BYTES) || 500 * 1024 * 1024,
      usedBytes: 0,
      remainingBytes: Number(window.APP_OFFLINE_QUOTA_BYTES) || 500 * 1024 * 1024,
      percentUsed: 0,
      count: 0,
    },
    recycleBin: [],
    stats: {
      total_documents: 0,
      recycle_bin_count: 0,
      storage_used_bytes: 0,
      storage_quota_bytes: 524288000,
      category_counts: {},
    },
    selectedCategoryView: "All",
    searchMode: "fulltext",
    activeModalDocId: null,
    activeObjectUrl: null,
    pollTimers: new Map(),
  };

  const CLOUD_ONLY_SECTIONS = new Set(["upload", "recycle-bin", "search", "settings"]);

  function revokeActiveObjectUrl() {
    if (state.activeObjectUrl) {
      URL.revokeObjectURL(state.activeObjectUrl);
      state.activeObjectUrl = null;
    }
  }

  function registerServiceWorker() {
    if (!("serviceWorker" in navigator)) return;
    navigator.serviceWorker
      .register("/sw.js", { scope: "/" })
      .then((reg) => {
        if (navigator.onLine && reg.active) {
          reg.active.postMessage({ type: "CACHE_DASHBOARD_SHELL" });
        }
        reg.addEventListener("updatefound", () => {
          const worker = reg.installing;
          if (!worker) return;
          worker.addEventListener("statechange", () => {
            if (worker.state === "installed" && navigator.serviceWorker.controller) {
              worker.postMessage({ type: "SKIP_WAITING" });
            }
          });
        });
      })
      .catch(() => {
        // Service worker registration skipped (e.g. unsupported context)
      });
  }

  function updateNetworkIndicator() {
    const pill = document.getElementById("network-status-pill");
    const text = document.getElementById("network-status-text");
    if (!pill || !text) return;
    pill.classList.toggle("online", state.isOnline);
    pill.classList.toggle("offline", !state.isOnline);
    text.textContent = state.isOnline ? "Online" : "Offline";
  }

  function applyAccessModeUI() {
    const isOffline = state.accessMode === "offline";
    document.getElementById("mode-btn-online")?.classList.toggle("active", !isOffline);
    document.getElementById("mode-btn-offline")?.classList.toggle("active", isOffline);
    document.getElementById("offline-mode-banner")?.classList.toggle("hidden", !isOffline);

    // Disable cloud-only controls when in Offline Mode
    document.querySelectorAll(".cloud-only-control").forEach((el) => {
      el.classList.toggle("offline-only-disabled", isOffline);
      if ("disabled" in el) el.disabled = isOffline;
    });

    navItems.forEach((btn) => {
      const sec = btn.dataset.section;
      if (CLOUD_ONLY_SECTIONS.has(sec)) {
        btn.classList.toggle("offline-only-disabled", isOffline);
      }
    });

    if (isOffline) {
      renderOfflineSection();
      switchSection("offline");
    } else {
      renderRecentDocuments();
      renderMyDocuments();
      renderCategoriesSection();
    }
  }

  async function setAccessMode(mode) {
    if (mode === "online" && !navigator.onLine) {
      showToast("No internet connection detected. Staying in Offline Mode.", "warning");
      state.accessMode = "offline";
      applyAccessModeUI();
      return;
    }
    state.accessMode = mode === "offline" ? "offline" : "online";
    applyAccessModeUI();
    if (state.accessMode === "online") {
      switchSection("dashboard");
      await loadDocuments();
      await runSyncCheck(true);
    } else {
      await refreshOfflineVaultState();
      renderOfflineSection();
    }
  }

  // DOM References
  const sidebar = document.getElementById("sidebar");
  const mobileMenuBtn = document.getElementById("mobile-menu-btn");
  const toastEl = document.getElementById("global-toast");
  const navItems = document.querySelectorAll(".nav-item[data-section]");
  const sections = document.querySelectorAll(".app-section");

  function showToast(message, type = "info") {
    toastEl.textContent = message;
    toastEl.className = `alert alert-${type}`;
    toastEl.classList.remove("hidden");
    window.clearTimeout(toastEl._hideTimer);
    toastEl._hideTimer = window.setTimeout(() => {
      toastEl.classList.add("hidden");
    }, 5500);
  }

  function switchSection(sectionName) {
    if (state.accessMode === "offline" && CLOUD_ONLY_SECTIONS.has(sectionName)) {
      showToast("This feature requires internet access. Switch to Online Mode to use it.", "warning");
      sectionName = "offline";
    }
    sections.forEach((sec) => {
      sec.classList.toggle("hidden", sec.id !== `section-${sectionName}`);
    });
    navItems.forEach((item) => {
      item.classList.toggle("active", item.dataset.section === sectionName);
    });
    if (sidebar.classList.contains("open")) {
      sidebar.classList.remove("open");
    }

    if (sectionName === "offline") {
      refreshOfflineVaultState().then(renderOfflineSection);
    }
    if (sectionName === "recycle-bin") loadRecycleBin();
    if (sectionName === "settings") loadSettings();
  }

  document.getElementById("mode-btn-online")?.addEventListener("click", () => setAccessMode("online"));
  document.getElementById("mode-btn-offline")?.addEventListener("click", () => setAccessMode("offline"));
  document.getElementById("switch-back-online-btn")?.addEventListener("click", () => setAccessMode("online"));
  document.getElementById("offline-sync-check-btn")?.addEventListener("click", () => runSyncCheck(false));

  window.addEventListener("online", async () => {
    state.isOnline = true;
    updateNetworkIndicator();
    showToast("Internet connection restored. Checking offline documents for cloud updates...", "success");
    if (state.accessMode === "online") {
      await loadDocuments();
    }
    await runSyncCheck(true);
  });

  window.addEventListener("offline", () => {
    state.isOnline = false;
    updateNetworkIndicator();
    state.accessMode = "offline";
    applyAccessModeUI();
    showToast("You are offline. Switched to Offline Mode showing cached documents only.", "warning");
  });

  // Navigation & Quick Jumps
  navItems.forEach((btn) => {
    btn.addEventListener("click", () => switchSection(btn.dataset.section));
  });

  document.querySelectorAll("[data-jump]").forEach((btn) => {
    btn.addEventListener("click", () => switchSection(btn.dataset.jump));
  });

  document.getElementById("topbar-upload-btn")?.addEventListener("click", () => {
    switchSection("upload");
  });
  document.getElementById("dash-upload-cta")?.addEventListener("click", () => {
    switchSection("upload");
  });

  mobileMenuBtn?.addEventListener("click", () => {
    sidebar.classList.toggle("open");
  });

  document.getElementById("logout-btn")?.addEventListener("click", async () => {
    try {
      if (window.OfflineVault && state.userId) {
        await window.OfflineVault.clearUserVault(state.userId);
        window.OfflineVault.clearActiveUserMarker();
      }
      await ApiClient.post("/api/auth/logout");
    } finally {
      window.location.href = "/login";
    }
  });

  // Modal Close Handlers
  document.querySelectorAll("[data-close-modal]").forEach((btn) => {
    btn.addEventListener("click", () => {
      const target = document.getElementById(btn.dataset.closeModal);
      if (target) {
        target.classList.add("hidden");
        if (target.id === "modal-pdf-viewer") {
          document.getElementById("pdf-modal-frame").src = "about:blank";
          destroyActivePdfViewer();
          revokeActiveObjectUrl();
        }
      }
    });
  });

  // Status Badge Helper
  function getStatusBadge(doc) {
    const status = doc.processing_status || "pending";
    if (status === "completed") {
      return '<span class="badge badge-success">AI Ready</span>';
    }
    if (status === "ocr_required") {
      return '<span class="badge badge-warning">OCR Required</span>';
    }
    if (status === "failed") {
      return '<span class="badge badge-danger">Processing Error</span>';
    }
    return '<span class="badge badge-info">Analyzing...</span>';
  }

  function getOfflineStatusBadge(doc) {
    const cached = state.offlineMap.get(doc.id);
    if (!cached) {
      if (doc.is_offline_selected) {
        return '<span class="badge badge-update">Selected for Offline, Download Required</span>';
      }
      return '<span class="badge badge-cloud-only">Cloud Only</span>';
    }
    if (cached.sync_status === "update_available") {
      return '<span class="badge badge-update">Update Available</span>';
    }
    if (cached.sync_status === "sync_pending") {
      return '<span class="badge badge-sync-pending">Sync Pending</span>';
    }
    return '<span class="badge badge-offline">Available Offline on This Device</span>';
  }

  function getFileExtensionLabel(filename) {
    const idx = (filename || "").lastIndexOf(".");
    return idx >= 0 ? filename.slice(idx + 1).toUpperCase() : "FILE";
  }

  // Document Card Builder (Hover displays saved DB summary without calling Gemini)
  function renderDocumentCard(doc) {
    const summaryText =
      doc.summary ||
      (doc.ocr_required
        ? "Scanned PDF detected — no selectable text found. OCR is required before AI summarization."
        : doc.processing_status === "failed"
        ? doc.processing_error || "AI analysis encountered an error."
        : "Processing document text and generating summary...");

    const categoryBadge = `<span class="badge badge-category">${escapeHtml(
      doc.category || "Other Documents"
    )}</span>`;
    const versionBadge = `<span class="badge badge-info">v${Number(
      doc.current_version || 1
    )}</span>`;
    const formatBadge = `<span class="badge badge-cloud-only">${escapeHtml(
      getFileExtensionLabel(doc.filename)
    )}</span>`;
    const cached = state.offlineMap.get(doc.id);
    const offlineActionBtn = !cached
      ? doc.is_offline_selected
        ? `<button type="button" class="btn btn-primary btn-sm" data-action="cache-offline" data-id="${escapeHtml(
            doc.id
          )}">Download for Offline</button>
           <button type="button" class="btn btn-secondary btn-sm" data-action="remove-offline" data-id="${escapeHtml(
             doc.id
           )}">Remove Offline</button>`
        : `<button type="button" class="btn btn-secondary btn-sm" data-action="cache-offline" data-id="${escapeHtml(
            doc.id
          )}">Make Available Offline</button>`
      : cached.sync_status === "update_available"
      ? `<button type="button" class="btn btn-primary btn-sm" data-action="cache-offline" data-id="${escapeHtml(
          doc.id
        )}">Update Offline Copy</button>
         <button type="button" class="btn btn-secondary btn-sm" data-action="remove-offline" data-id="${escapeHtml(
           doc.id
         )}">Remove Offline</button>`
      : `<button type="button" class="btn btn-secondary btn-sm" data-action="remove-offline" data-id="${escapeHtml(
          doc.id
        )}">Remove Offline</button>`;

    return `
      <article class="doc-card" data-doc-id="${escapeHtml(doc.id)}" tabindex="0">
        <div class="doc-hover-popover" aria-hidden="true">
          <div class="doc-hover-popover-title">Saved AI Summary</div>
          <p>${escapeHtml(summaryText)}</p>
        </div>

        <div class="doc-card-top">
          <h3 class="doc-title">${escapeHtml(doc.filename)}</h3>
        </div>

        <div class="badge-row">
          ${categoryBadge}
          ${getStatusBadge(doc)}
          ${getOfflineStatusBadge(doc)}
          ${formatBadge}
          ${versionBadge}
        </div>

        <div class="doc-meta">
          <span>Size: ${escapeHtml(formatBytes(doc.file_size))}</span>
          <span>Pages: ${Number(doc.page_count || 0)}</span>
          <span>Uploaded: ${escapeHtml(formatDate(doc.created_at))}</span>
        </div>

        <div class="doc-summary-preview"><p class="doc-summary-clamp">${escapeHtml(summaryText)}</p></div>

        <div class="doc-actions">
          <button type="button" class="btn btn-primary btn-sm" data-action="view" data-id="${escapeHtml(doc.id)}">
            View
          </button>
          ${offlineActionBtn}
          <button type="button" class="btn btn-secondary btn-sm" data-action="summary" data-id="${escapeHtml(doc.id)}">
            AI Summary
          </button>
          <button type="button" class="btn btn-secondary btn-sm" data-action="versions" data-id="${escapeHtml(doc.id)}">
            Versions
          </button>
          <a href="/api/documents/${encodeURIComponent(doc.id)}/file?download=1" class="btn btn-secondary btn-sm">
            Download
          </a>
          <button type="button" class="btn btn-danger-outline btn-sm" data-action="delete" data-id="${escapeHtml(doc.id)}">
            Delete
          </button>
        </div>
      </article>
    `;
  }

  function bindDocumentCardActions(container) {
    container.querySelectorAll("[data-action]").forEach((btn) => {
      btn.addEventListener("click", async () => {
        const docId = btn.dataset.id;
        const action = btn.dataset.action;
        if (action === "view") openPdfModal(docId);
        if (action === "summary") openSummaryModal(docId);
        if (action === "versions") openVersionsModal(docId);
        if (action === "delete") await moveToRecycleBin(docId);
        if (action === "cache-offline") await makeAvailableOffline(docId, btn);
        if (action === "remove-offline") await removeOfflineCopy(docId);
        if (action === "open-offline") await openOfflineDocumentModal(docId);
      });
    });
  }

  function emptyStateHtml(title, body, ctaText = "") {
    return `
      <div class="panel" style="grid-column: 1 / -1; text-align: center; padding: 36px 20px;">
        <h3 style="margin-bottom: 6px;">${escapeHtml(title)}</h3>
        <p style="color: var(--text-muted); margin-bottom: ${ctaText ? "16px" : "0"};">${escapeHtml(body)}</p>
        ${
          ctaText
            ? `<button type="button" class="btn btn-primary" data-empty-upload="1">${escapeHtml(ctaText)}</button>`
            : ""
        }
      </div>
    `;
  }

  // Load All Documents & Stats
  async function loadDocuments() {
    try {
      const data = await ApiClient.get("/api/documents");
      state.documents = data.documents || [];
      state.stats = data.stats || state.stats;

      renderDashboardStats();
      await refreshOfflineVaultState();
      renderRecentDocuments();
      renderMyDocuments();
      renderCategoriesSection();
      renderSummariesSection();
      renderOfflineSection();
      populateUploadTargetOptions();

      // Poll any documents currently pending or processing
      state.documents.forEach((doc) => {
        if (doc.processing_status === "pending" || doc.processing_status === "processing") {
          startStatusPolling(doc.id);
        }
      });
    } catch (err) {
      if (err.status === 401) {
        window.location.href = "/login";
        return;
      }
      showToast(err.message, "error");
    }
  }

  function renderDashboardStats() {
    const s = state.stats;
    document.getElementById("stat-total-docs").textContent = String(s.total_documents || 0);
    document.getElementById("nav-badge-total").textContent = String(s.total_documents || 0);
    document.getElementById("stat-recycle-count").textContent = String(s.recycle_bin_count || 0);
    document.getElementById("nav-badge-recycle").textContent = String(s.recycle_bin_count || 0);

    const used = Number(s.storage_used_bytes || 0);
    const quota = Math.max(1, Number(s.storage_quota_bytes || 524288000));
    const pct = Math.min(100, Math.round((used / quota) * 100));

    document.getElementById("stat-storage-used").textContent = formatBytes(used);
    document.getElementById("stat-storage-bar").style.width = `${pct}%`;
    document.getElementById("stat-storage-quota").textContent = `of ${formatBytes(quota)} (${pct}% used)`;

    const catCounts = s.category_counts || {};
    const activeCatCount = Object.values(catCounts).filter((n) => n > 0).length;
    document.getElementById("stat-categories-active").textContent = String(activeCatCount);

    const chipContainer = document.getElementById("dashboard-category-chips");
    chipContainer.innerHTML = (window.APP_CATEGORIES || [])
      .map((cat) => {
        const count = catCounts[cat] || 0;
        return `
          <button type="button" class="category-card" data-dash-cat="${escapeHtml(cat)}">
            <div class="category-card-name">${escapeHtml(cat)}</div>
            <div class="category-card-count">${count}</div>
          </button>
        `;
      })
      .join("");

    chipContainer.querySelectorAll("[data-dash-cat]").forEach((btn) => {
      btn.addEventListener("click", () => {
        state.selectedCategoryView = btn.dataset.dashCat;
        switchSection("categories");
        renderCategoriesSection();
      });
    });
  }

  function renderRecentDocuments() {
    const grid = document.getElementById("recent-docs-grid");
    const recent = state.documents.slice(0, 6);
    if (!recent.length) {
      grid.innerHTML = emptyStateHtml(
        "No documents uploaded yet",
        "Upload your first PDF document to see automatic AI categorization, summarization, and semantic indexing.",
        "+ Upload Your First PDF"
      );
      grid.querySelector("[data-empty-upload]")?.addEventListener("click", () => switchSection("upload"));
      return;
    }
    grid.innerHTML = recent.map(renderDocumentCard).join("");
    bindDocumentCardActions(grid);
  }

  function renderMyDocuments() {
    const grid = document.getElementById("my-docs-grid");
    const filterCat = document.getElementById("docs-filter-category").value;
    const sortBy = document.getElementById("docs-sort-by").value;

    let docs = [...state.documents];
    if (filterCat !== "All") {
      docs = docs.filter((d) => d.category === filterCat);
    }

    if (sortBy === "oldest") {
      docs.sort((a, b) => new Date(a.created_at) - new Date(b.created_at));
    } else if (sortBy === "name") {
      docs.sort((a, b) => (a.filename || "").localeCompare(b.filename || ""));
    } else if (sortBy === "size") {
      docs.sort((a, b) => Number(b.file_size || 0) - Number(a.file_size || 0));
    } else {
      docs.sort((a, b) => new Date(b.created_at) - new Date(a.created_at));
    }

    if (!docs.length) {
      grid.innerHTML = emptyStateHtml(
        "No matching documents",
        filterCat === "All"
          ? "Upload a PDF document to get started."
          : `No documents found in category "${filterCat}".`,
        "Upload PDF"
      );
      grid.querySelector("[data-empty-upload]")?.addEventListener("click", () => switchSection("upload"));
      return;
    }
    grid.innerHTML = docs.map(renderDocumentCard).join("");
    bindDocumentCardActions(grid);
  }

  document.getElementById("docs-filter-category")?.addEventListener("change", renderMyDocuments);
  document.getElementById("docs-sort-by")?.addEventListener("change", renderMyDocuments);

  function renderCategoriesSection() {
    const catGrid = document.getElementById("categories-cards-grid");
    const docsGrid = document.getElementById("category-docs-grid");
    const heading = document.getElementById("category-selected-heading");
    const catCounts = state.stats.category_counts || {};

    const allCats = ["All", ...(window.APP_CATEGORIES || [])];
    catGrid.innerHTML = allCats
      .map((cat) => {
        const count = cat === "All" ? state.documents.length : catCounts[cat] || 0;
        const activeClass = state.selectedCategoryView === cat ? "active" : "";
        return `
          <button type="button" class="category-card ${activeClass}" data-cat-pick="${escapeHtml(cat)}">
            <div class="category-card-name">${escapeHtml(cat === "All" ? "All Categories" : cat)}</div>
            <div class="category-card-count">${count}</div>
          </button>
        `;
      })
      .join("");

    catGrid.querySelectorAll("[data-cat-pick]").forEach((btn) => {
      btn.addEventListener("click", () => {
        state.selectedCategoryView = btn.dataset.catPick;
        renderCategoriesSection();
      });
    });

    const selected = state.selectedCategoryView;
    heading.textContent = selected === "All" ? "All Categorized Documents" : selected;
    const filtered =
      selected === "All" ? state.documents : state.documents.filter((d) => d.category === selected);

    if (!filtered.length) {
      docsGrid.innerHTML = emptyStateHtml(
        `No documents in ${selected}`,
        "Upload a document or manually reassign an existing document's category from its AI Summary dialog."
      );
      return;
    }
    docsGrid.innerHTML = filtered.map(renderDocumentCard).join("");
    bindDocumentCardActions(docsGrid);
  }

  function renderSummariesSection() {
    const container = document.getElementById("summaries-list");
    if (!state.documents.length) {
      container.innerHTML = emptyStateHtml(
        "No AI summaries generated yet",
        "Uploaded PDFs are summarized automatically by Google Gemini and stored in PostgreSQL."
      );
      return;
    }

    container.innerHTML = state.documents
      .map((doc) => {
        const summaryBody = doc.ocr_required
          ? "Scanned PDF detected: No selectable text was found in this PDF. OCR is required before Gemini can generate a summary."
          : doc.summary || doc.processing_error || "AI summary is being generated...";
        return `
          <div class="panel">
            <div class="panel-header">
              <div>
                <h3 style="font-size: 1.08rem;">${escapeHtml(doc.filename)}</h3>
                <div class="badge-row" style="margin-top: 6px;">
                  <span class="badge badge-category">${escapeHtml(doc.category)}</span>
                  ${
                    doc.category_manually_edited
                      ? '<span class="badge badge-info">User Corrected</span>'
                      : '<span class="badge badge-success">AI Categorized</span>'
                  }
                  ${getStatusBadge(doc)}
                </div>
              </div>
              <div style="display: flex; gap: 8px; flex-wrap: wrap;">
                <button type="button" class="btn btn-secondary btn-sm" data-sum-reanalyze="${escapeHtml(doc.id)}">
                  Re-analyze
                </button>
                <button type="button" class="btn btn-primary btn-sm" data-sum-view="${escapeHtml(doc.id)}">
                  View PDF
                </button>
              </div>
            </div>
            <p>${escapeHtml(summaryBody)}</p>
          </div>
        `;
      })
      .join("");

    container.querySelectorAll("[data-sum-view]").forEach((btn) => {
      btn.addEventListener("click", () => openPdfModal(btn.dataset.sumView));
    });
    container.querySelectorAll("[data-sum-reanalyze]").forEach((btn) => {
      btn.addEventListener("click", () => triggerReanalyze(btn.dataset.sumReanalyze));
    });
  }

  // Upload Handling & Status Polling
  const targetDocSelect = document.getElementById("upload-target-doc");
  const changeNoteGroup = document.getElementById("upload-change-note-group");
  const dropzone = document.getElementById("dropzone");
  const fileInput = document.getElementById("file-input");
  const uploadStatusBox = document.getElementById("upload-status-box");

  function populateUploadTargetOptions() {
    const currentVal = targetDocSelect.value;
    targetDocSelect.innerHTML =
      '<option value="">New Document (v1)</option>' +
      state.documents
        .map(
          (doc) =>
            `<option value="${escapeHtml(doc.id)}">New Version of: ${escapeHtml(
              doc.filename
            )} (current v${Number(doc.current_version || 1)})</option>`
        )
        .join("");
    if (currentVal && state.documents.some((d) => d.id === currentVal)) {
      targetDocSelect.value = currentVal;
    }
    changeNoteGroup.classList.toggle("hidden", !targetDocSelect.value);
  }

  targetDocSelect?.addEventListener("change", () => {
    changeNoteGroup.classList.toggle("hidden", !targetDocSelect.value);
  });

  document.getElementById("browse-file-btn")?.addEventListener("click", (e) => {
    e.stopPropagation();
    fileInput.click();
  });

  dropzone?.addEventListener("click", () => fileInput.click());
  dropzone?.addEventListener("keydown", (e) => {
    if (e.key === "Enter" || e.key === " ") {
      e.preventDefault();
      fileInput.click();
    }
  });

  dropzone?.addEventListener("dragover", (e) => {
    e.preventDefault();
    dropzone.classList.add("drag-over");
  });
  dropzone?.addEventListener("dragleave", () => dropzone.classList.remove("drag-over"));
  dropzone?.addEventListener("drop", (e) => {
    e.preventDefault();
    dropzone.classList.remove("drag-over");
    const file = e.dataTransfer?.files?.[0];
    if (file) handleFileUpload(file);
  });

  fileInput?.addEventListener("change", () => {
    const file = fileInput.files?.[0];
    if (file) handleFileUpload(file);
    fileInput.value = "";
  });

  async function handleFileUpload(file) {
    const allowed = String(
      window.APP_ALLOWED_EXTENSIONS || ".pdf,.docx,.xlsx,.xls,.pptx,.jpg,.jpeg,.png,.txt"
    )
      .split(",")
      .map((s) => s.trim().toLowerCase());
    const dotIdx = file.name.lastIndexOf(".");
    const ext = dotIdx >= 0 ? file.name.slice(dotIdx).toLowerCase() : "";

    if (!allowed.includes(ext)) {
      uploadStatusBox.textContent = `Unsupported file type. Allowed: ${allowed
        .map((e) => e.replace(".", "").toUpperCase())
        .join(", ")}.`;
      uploadStatusBox.className = "alert alert-error";
      uploadStatusBox.classList.remove("hidden");
      return;
    }

    uploadStatusBox.textContent = `Uploading "${file.name}" to Supabase Cloud Storage & creating backup copy...`;
    uploadStatusBox.className = "alert alert-info";
    uploadStatusBox.classList.remove("hidden");

    const formData = new FormData();
    formData.append("file", file);

    const targetDocId = targetDocSelect.value;
    let url = "/api/documents/upload";
    if (targetDocId) {
      url = `/api/documents/${encodeURIComponent(targetDocId)}/versions`;
      const note = document.getElementById("upload-change-note").value.trim();
      if (note) formData.append("change_note", note);
    }

    try {
      const res = await ApiClient.post(url, formData);
      const uploadedDoc = res.document;
      uploadStatusBox.textContent =
        `Cloud upload & backup succeeded for "${file.name}". ` +
        `Extracting text with PyMuPDF, analyzing with Gemini AI, and generating semantic embeddings...`;
      uploadStatusBox.className = "alert alert-info";
      await loadDocuments();
      if (uploadedDoc?.id) {
        startStatusPolling(uploadedDoc.id, true);
      }
    } catch (err) {
      uploadStatusBox.textContent = err.message;
      uploadStatusBox.className = "alert alert-error";
    }
  }

  function startStatusPolling(docId, updateUploadBox = false) {
    if (state.pollTimers.has(docId)) return;
    let attempts = 0;

    const timer = window.setInterval(async () => {
      attempts += 1;
      if (attempts > 45) {
        window.clearInterval(timer);
        state.pollTimers.delete(docId);
        return;
      }
      try {
        const statusData = await ApiClient.get(`/api/documents/${encodeURIComponent(docId)}/status`);
        const st = statusData.processing_status;
        if (st === "completed" || st === "ocr_required" || st === "failed") {
          window.clearInterval(timer);
          state.pollTimers.delete(docId);
          await loadDocuments();

          if (updateUploadBox && !uploadStatusBox.classList.contains("hidden")) {
            if (st === "completed") {
              uploadStatusBox.textContent = `Processing complete! Categorized as "${statusData.category}" and indexed for Full-Text & Semantic Search.`;
              uploadStatusBox.className = "alert alert-success";
            } else if (st === "ocr_required") {
              uploadStatusBox.textContent =
                statusData.processing_error ||
                "Scanned PDF detected — OCR is required before text search and AI summary can run.";
              uploadStatusBox.className = "alert alert-warning";
            } else {
              uploadStatusBox.textContent = statusData.processing_error || "AI processing failed.";
              uploadStatusBox.className = "alert alert-error";
            }
          }
        }
      } catch (_err) {
        window.clearInterval(timer);
        state.pollTimers.delete(docId);
      }
    }, 2000);

    state.pollTimers.set(docId, timer);
  }

  // Configure local bundled PDF.js worker (zero external CDN dependency)
  if (window.pdfjsLib && window.pdfjsLib.GlobalWorkerOptions) {
    window.pdfjsLib.GlobalWorkerOptions.workerSrc = "/static/vendor/pdfjs/pdf.worker.min.js";
  }

  const pdfViewerState = {
    doc: null,
    scale: 1.0,
    currentPage: 1,
    totalPages: 0,
    renderToken: 0,
  };

  function setPdfStatus(message, isError = false) {
    const statusEl = document.getElementById("pdfjs-status");
    if (!statusEl) return;
    if (!message) {
      statusEl.classList.add("hidden");
      statusEl.textContent = "";
      statusEl.classList.remove("error");
      return;
    }
    statusEl.textContent = message;
    statusEl.classList.toggle("error", Boolean(isError));
    statusEl.classList.remove("hidden");
  }

  function updatePdfToolbar() {
    const pageInfo = document.getElementById("pdfjs-page-info");
    const zoomInfo = document.getElementById("pdfjs-zoom-info");
    const prevBtn = document.getElementById("pdfjs-prev-btn");
    const nextBtn = document.getElementById("pdfjs-next-btn");
    const zoomOutBtn = document.getElementById("pdfjs-zoom-out-btn");
    const zoomInBtn = document.getElementById("pdfjs-zoom-in-btn");

    const total = pdfViewerState.totalPages || 0;
    const cur = total ? pdfViewerState.currentPage : 0;
    if (pageInfo) pageInfo.textContent = total ? `Page ${cur} / ${total}` : "Page —";
    if (zoomInfo) zoomInfo.textContent = `${Math.round(pdfViewerState.scale * 100)}%`;
    if (prevBtn) prevBtn.disabled = cur <= 1;
    if (nextBtn) nextBtn.disabled = !total || cur >= total;
    if (zoomOutBtn) zoomOutBtn.disabled = !total || pdfViewerState.scale <= 0.5;
    if (zoomInBtn) zoomInBtn.disabled = !total || pdfViewerState.scale >= 3.0;
  }

  async function destroyActivePdfViewer() {
    pdfViewerState.renderToken += 1;
    const prevDoc = pdfViewerState.doc;
    pdfViewerState.doc = null;
    pdfViewerState.totalPages = 0;
    pdfViewerState.currentPage = 1;
    const container = document.getElementById("pdfjs-pages-container");
    if (container) container.innerHTML = "";
    setPdfStatus("");
    updatePdfToolbar();
    if (prevDoc && typeof prevDoc.destroy === "function") {
      try {
        await prevDoc.destroy();
      } catch (_err) {
        // Ignore cleanup errors
      }
    }
  }

  async function computeFitWidthScale(pdfDoc) {
    try {
      const firstPage = await pdfDoc.getPage(1);
      const viewport = firstPage.getViewport({ scale: 1.0 });
      const container = document.getElementById("pdfjs-pages-container");
      const availWidth = Math.max(240, (container?.clientWidth || window.innerWidth - 48) - 24);
      const rawScale = availWidth / viewport.width;
      return Math.max(0.5, Math.min(2.2, Number(rawScale.toFixed(2))));
    } catch (_err) {
      return 1.0;
    }
  }

  async function renderAllPdfPages() {
    const pdfDoc = pdfViewerState.doc;
    const container = document.getElementById("pdfjs-pages-container");
    if (!pdfDoc || !container) return;

    const myToken = ++pdfViewerState.renderToken;
    container.innerHTML = "";
    setPdfStatus(`Rendering ${pdfDoc.numPages} page(s)...`);
    updatePdfToolbar();

    const dpr = Math.min(window.devicePixelRatio || 1, 2);

    try {
      for (let pageNum = 1; pageNum <= pdfDoc.numPages; pageNum += 1) {
        if (myToken !== pdfViewerState.renderToken) return;
        const page = await pdfDoc.getPage(pageNum);
        if (myToken !== pdfViewerState.renderToken) return;

        const cssViewport = page.getViewport({ scale: pdfViewerState.scale });
        const renderViewport = page.getViewport({ scale: pdfViewerState.scale * dpr });

        const wrapper = document.createElement("div");
        wrapper.className = "pdfjs-page-wrapper";
        wrapper.dataset.pageNumber = String(pageNum);
        wrapper.style.width = `${Math.floor(cssViewport.width)}px`;
        wrapper.style.height = `${Math.floor(cssViewport.height)}px`;

        const canvas = document.createElement("canvas");
        canvas.className = "pdfjs-page-canvas";
        canvas.width = Math.floor(renderViewport.width);
        canvas.height = Math.floor(renderViewport.height);
        canvas.style.width = `${Math.floor(cssViewport.width)}px`;
        canvas.style.height = `${Math.floor(cssViewport.height)}px`;

        wrapper.appendChild(canvas);
        container.appendChild(wrapper);

        const ctx = canvas.getContext("2d", { alpha: false });
        await page.render({ canvasContext: ctx, viewport: renderViewport }).promise;
      }
      if (myToken === pdfViewerState.renderToken) {
        setPdfStatus("");
        updatePdfToolbar();
      }
    } catch (err) {
      if (myToken === pdfViewerState.renderToken) {
        setPdfStatus(`Could not render PDF page: ${err.message || err}`, true);
      }
    }
  }

  function scrollToPdfPage(pageNum) {
    const container = document.getElementById("pdfjs-pages-container");
    if (!container || !pdfViewerState.totalPages) return;
    const targetNum = Math.max(1, Math.min(pdfViewerState.totalPages, pageNum));
    const el = container.querySelector(`[data-page-number="${targetNum}"]`);
    if (el) {
      el.scrollIntoView({ behavior: "smooth", block: "start" });
      pdfViewerState.currentPage = targetNum;
      updatePdfToolbar();
    }
  }

  async function loadPdfIntoCanvasViewer({ pdfBytes, downloadUrl, filename }) {
    await destroyActivePdfViewer();
    const viewer = document.getElementById("pdfjs-viewer");
    const frame = document.getElementById("pdf-modal-frame");

    if (!window.pdfjsLib) {
      // Fallback only if PDF.js failed to load
      viewer?.classList.add("hidden");
      if (frame) {
        frame.src = downloadUrl;
        frame.classList.remove("hidden");
      }
      return;
    }

    frame?.classList.add("hidden");
    viewer?.classList.remove("hidden");
    setPdfStatus(`Loading "${filename}"...`);

    try {
      const loadingTask = window.pdfjsLib.getDocument({
        data: pdfBytes,
        // Disable font/eval hazards on strict mobile contexts while keeping crisp text
        isEvalSupported: false,
      });
      const pdfDoc = await loadingTask.promise;
      pdfViewerState.doc = pdfDoc;
      pdfViewerState.totalPages = pdfDoc.numPages;
      pdfViewerState.currentPage = 1;
      pdfViewerState.scale = await computeFitWidthScale(pdfDoc);
      await renderAllPdfPages();
    } catch (err) {
      const message =
        err && err.name === "PasswordException"
          ? "This PDF is password-protected and cannot be previewed inline."
          : `Failed to open PDF inside viewer: ${err.message || err}. You can still use Download Original.`;
      setPdfStatus(message, true);
    }
  }

  // Bind PDF.js Toolbar Controls
  document.getElementById("pdfjs-prev-btn")?.addEventListener("click", () => {
    scrollToPdfPage(pdfViewerState.currentPage - 1);
  });
  document.getElementById("pdfjs-next-btn")?.addEventListener("click", () => {
    scrollToPdfPage(pdfViewerState.currentPage + 1);
  });
  document.getElementById("pdfjs-zoom-out-btn")?.addEventListener("click", async () => {
    if (!pdfViewerState.doc) return;
    pdfViewerState.scale = Math.max(0.5, Number((pdfViewerState.scale - 0.25).toFixed(2)));
    await renderAllPdfPages();
  });
  document.getElementById("pdfjs-zoom-in-btn")?.addEventListener("click", async () => {
    if (!pdfViewerState.doc) return;
    pdfViewerState.scale = Math.min(3.0, Number((pdfViewerState.scale + 0.25).toFixed(2)));
    await renderAllPdfPages();
  });
  document.getElementById("pdfjs-fit-width-btn")?.addEventListener("click", async () => {
    if (!pdfViewerState.doc) return;
    pdfViewerState.scale = await computeFitWidthScale(pdfViewerState.doc);
    await renderAllPdfPages();
  });
  document.getElementById("pdfjs-pages-container")?.addEventListener("scroll", () => {
    const container = document.getElementById("pdfjs-pages-container");
    if (!container || !pdfViewerState.totalPages) return;
    const wrappers = container.querySelectorAll(".pdfjs-page-wrapper");
    const containerTop = container.getBoundingClientRect().top + 80;
    let visiblePage = pdfViewerState.currentPage;
    for (const w of wrappers) {
      const rect = w.getBoundingClientRect();
      if (rect.top <= containerTop && rect.bottom >= containerTop - 40) {
        visiblePage = Number(w.dataset.pageNumber || visiblePage);
        break;
      }
    }
    if (visiblePage !== pdfViewerState.currentPage) {
      pdfViewerState.currentPage = visiblePage;
      updatePdfToolbar();
    }
  });

  function showBlobInModal({ title, url, mimeType, filename, isOffline, blob = null }) {
    const modal = document.getElementById("modal-pdf-viewer");
    const pdfjsViewer = document.getElementById("pdfjs-viewer");
    const frame = document.getElementById("pdf-modal-frame");
    const img = document.getElementById("doc-modal-image");
    const textPre = document.getElementById("doc-modal-text");
    const fallback = document.getElementById("doc-modal-fallback");
    const fallbackLink = document.getElementById("doc-modal-fallback-link");
    const fallbackDesc = document.getElementById("doc-modal-fallback-desc");
    const dl = document.getElementById("pdf-modal-download");

    document.getElementById("pdf-modal-title").textContent = isOffline
      ? `${title} (Offline Copy)`
      : title;
    dl.href = isOffline ? url : `${url}?download=1`;
    dl.download = filename || "document";

    pdfjsViewer?.classList.add("hidden");
    frame.classList.add("hidden");
    img.classList.add("hidden");
    textPre.classList.add("hidden");
    fallback.classList.add("hidden");
    frame.src = "about:blank";
    destroyActivePdfViewer();

    modal.classList.remove("hidden");

    const mime = String(mimeType || "").toLowerCase();
    const ext = (filename || "").toLowerCase();

    if (mime === "application/pdf" || ext.endsWith(".pdf")) {
      if (blob instanceof Blob) {
        blob
          .arrayBuffer()
          .then((buf) =>
            loadPdfIntoCanvasViewer({
              pdfBytes: new Uint8Array(buf),
              downloadUrl: url,
              filename,
            })
          )
          .catch((err) => {
            pdfjsViewer?.classList.remove("hidden");
            setPdfStatus(`Unable to read cached PDF data: ${err.message || err}`, true);
          });
      } else {
        pdfjsViewer?.classList.remove("hidden");
        setPdfStatus(`Downloading "${filename}" for preview...`);
        fetch(url, { credentials: "same-origin", cache: "no-store" })
          .then((r) => {
            if (!r.ok) throw new Error(`HTTP ${r.status}`);
            return r.arrayBuffer();
          })
          .then((buf) =>
            loadPdfIntoCanvasViewer({
              pdfBytes: new Uint8Array(buf),
              downloadUrl: url,
              filename,
            })
          )
          .catch((err) => {
            setPdfStatus(`Could not load PDF: ${err.message || err}`, true);
          });
      }
    } else if (mime.startsWith("image/") || /\.(jpg|jpeg|png)$/.test(ext)) {
      img.src = url;
      img.classList.remove("hidden");
    } else if (mime.startsWith("text/") || ext.endsWith(".txt")) {
      textPre.textContent = "Loading text preview...";
      textPre.classList.remove("hidden");
      const textPromise = blob instanceof Blob ? blob.text() : fetch(url, { credentials: "same-origin" }).then((r) => r.text());
      textPromise
        .then((txt) => {
          textPre.textContent = txt;
        })
        .catch(() => {
          textPre.textContent = "Unable to preview text content.";
        });
    } else {
      fallbackLink.href = dl.href;
      fallbackLink.download = filename || "document";
      fallbackDesc.textContent = isOffline
        ? `"${filename}" is cached privately on this device in its original format (${getFileExtensionLabel(
            filename
          )}). Click below to open or save it.`
        : `"${filename}" is stored in Supabase Cloud Storage in its original format (${getFileExtensionLabel(
            filename
          )}). Click below to download it.`;
      fallback.classList.remove("hidden");
    }
  }

  // Modals: Multi-Format Document Viewer, AI Summary, Versions
  function openPdfModal(docId) {
    const doc = state.documents.find((d) => d.id === docId);
    if (!doc) return;
    if (state.accessMode === "offline") {
      openOfflineDocumentModal(docId);
      return;
    }
    revokeActiveObjectUrl();
    showBlobInModal({
      title: doc.filename,
      url: `/api/documents/${encodeURIComponent(docId)}/file`,
      mimeType: doc.mime_type || "",
      filename: doc.filename,
      isOffline: false,
    });
  }

  // ============================================================================
  // Offline Vault, Storage Manager & Cloud Sync Functions
  // ============================================================================

  function getRemoteOnlyOfflineSelections() {
    return (state.documents || []).filter(
      (doc) => doc.is_offline_selected && !state.offlineMap.has(doc.id)
    );
  }

  async function syncOfflineSelectionToCloud(docId, selected) {
    if (!navigator.onLine) return false;
    try {
      await ApiClient.patch(`/api/documents/${encodeURIComponent(docId)}/offline-selection`, {
        selected: Boolean(selected),
      });
      const localRef = state.documents.find((d) => d.id === docId);
      if (localRef) localRef.is_offline_selected = Boolean(selected);
      return true;
    } catch (err) {
      showToast(`Local copy updated, but cloud sync failed: ${err.message}`, "warning");
      return false;
    }
  }

  async function refreshOfflineVaultState() {
    if (!window.OfflineVault || !state.userId) return;
    try {
      const usage = await window.OfflineVault.getStorageUsage(state.userId);
      state.offlineUsage = usage;
      state.offlineDocs = usage.documents || [];
      state.offlineMap = new Map(state.offlineDocs.map((d) => [d.doc_id, d]));

      const badge = document.getElementById("nav-badge-offline");
      const remoteCount = getRemoteOnlyOfflineSelections().length;
      if (badge) badge.textContent = String((usage.count || 0) + remoteCount);
    } catch (_err) {
      // Ignore IndexedDB unavailable error gracefully
    }
  }

  async function makeAvailableOffline(docId, triggerBtn = null) {
    if (!window.OfflineVault || !state.userId) {
      showToast("Offline vault is unavailable in this browser.", "error");
      return;
    }
    if (!navigator.onLine) {
      showToast("Cannot download cloud documents while offline.", "warning");
      return;
    }

    const doc = state.documents.find((d) => d.id === docId);
    if (!doc) {
      showToast("Document metadata not found.", "error");
      return;
    }

    const originalLabel = triggerBtn ? triggerBtn.textContent : "";
    if (triggerBtn) {
      triggerBtn.disabled = true;
      triggerBtn.textContent = "Caching...";
    }

    try {
      // Pre-check file size vs remaining offline quota before downloading full bytes
      const usage = await window.OfflineVault.getStorageUsage(state.userId);
      const existing = state.offlineMap.get(docId);
      const reclaimed = existing ? Number(existing.file_size) || 0 : 0;
      const fileSize = Number(doc.file_size) || 0;
      if (usage.usedBytes - reclaimed + fileSize > usage.quotaBytes) {
        throw new Error(
          `Offline quota exceeded. "${doc.filename}" (${formatBytes(fileSize)}) ` +
            `needs more space than the ${formatBytes(usage.remainingBytes + reclaimed)} remaining ` +
            `of your ${formatBytes(usage.quotaBytes)} offline quota.`
        );
      }

      const resp = await fetch(`/api/documents/${encodeURIComponent(docId)}/file`, {
        credentials: "same-origin",
        cache: "no-store",
      });
      if (!resp.ok) {
        let msg = `Download failed (${resp.status})`;
        try {
          const errJson = await resp.json();
          if (errJson.error) msg = errJson.error;
        } catch (_e) {
          // Non-JSON response
        }
        throw new Error(msg);
      }

      const blob = await resp.blob();
      const checksum = resp.headers.get("X-Document-Checksum") || doc.checksum_sha256 || "";
      const version = Number(resp.headers.get("X-Document-Version") || doc.current_version || 1);

      await window.OfflineVault.saveDocument(
        state.userId,
        { ...doc, checksum_sha256: checksum, current_version: version },
        blob
      );
      await syncOfflineSelectionToCloud(docId, true);

      await refreshOfflineVaultState();
      renderRecentDocuments();
      renderMyDocuments();
      renderCategoriesSection();
      renderOfflineSection();
      showToast(
        `"${doc.filename}" is now Available Offline on This Device (${formatBytes(blob.size)}) and synced across your devices.`,
        "success"
      );
    } catch (err) {
      showToast(err.message, "error");
    } finally {
      if (triggerBtn) {
        triggerBtn.disabled = false;
        triggerBtn.textContent = originalLabel;
      }
    }
  }

  async function removeOfflineCopy(docId) {
    if (!window.OfflineVault || !state.userId) return;
    if (
      !window.confirm(
        "Remove this document's offline copy from this device? The original document in Supabase Cloud Storage will NOT be deleted."
      )
    ) {
      return;
    }
    try {
      await window.OfflineVault.removeDocument(state.userId, docId);
      await syncOfflineSelectionToCloud(docId, false);
      await refreshOfflineVaultState();
      renderRecentDocuments();
      renderMyDocuments();
      renderCategoriesSection();
      renderOfflineSection();
      showToast(
        "Offline copy removed and selection synced across your devices. Your original cloud document remains safe in Supabase.",
        "info"
      );
    } catch (err) {
      showToast(err.message, "error");
    }
  }

  async function openOfflineDocumentModal(docId) {
    if (!window.OfflineVault || !state.userId) return;
    try {
      const record = await window.OfflineVault.getDocument(state.userId, docId);
      if (!record || !record.blob) {
        showToast("This document is Cloud Only and requires an internet connection to open.", "warning");
        return;
      }
      revokeActiveObjectUrl();
      const objectUrl = URL.createObjectURL(record.blob);
      state.activeObjectUrl = objectUrl;
      showBlobInModal({
        title: record.filename,
        url: objectUrl,
        mimeType: record.mime_type || record.blob.type,
        filename: record.filename,
        isOffline: true,
        blob: record.blob,
      });
    } catch (err) {
      showToast(err.message, "error");
    }
  }

  async function runSyncCheck(silent = false) {
    if (!window.OfflineVault || !state.userId) return;
    if (!navigator.onLine) {
      if (!silent) showToast("Cannot check cloud updates while offline.", "warning");
      return;
    }

    await refreshOfflineVaultState();
    const cachedList = state.offlineDocs.map((d) => ({
      id: d.doc_id,
      version: d.version,
      checksum_sha256: d.checksum_sha256,
    }));

    const banner = document.getElementById("offline-sync-banner");
    if (!cachedList.length) {
      banner?.classList.add("hidden");
      if (!silent) showToast("No offline documents cached yet to sync.", "info");
      return;
    }

    try {
      const res = await ApiClient.post("/api/documents/sync-check", { cached: cachedList });
      const updates = res.updates_available || [];
      const deleted = res.deleted_in_cloud || [];

      for (const id of res.up_to_date || []) {
        await window.OfflineVault.updateSyncStatus(state.userId, id, {
          sync_status: "available_offline",
        });
      }
      for (const u of updates) {
        await window.OfflineVault.updateSyncStatus(state.userId, u.id, {
          sync_status: "update_available",
          cloud_version: u.cloud_version,
          cloud_checksum: u.cloud_checksum,
        });
      }
      for (const id of deleted) {
        await window.OfflineVault.updateSyncStatus(state.userId, id, {
          sync_status: "sync_pending",
        });
      }

      await refreshOfflineVaultState();
      renderRecentDocuments();
      renderMyDocuments();
      renderCategoriesSection();
      renderOfflineSection();

      if (updates.length > 0 || deleted.length > 0) {
        const parts = [];
        if (updates.length) parts.push(`${updates.length} cached document(s) have a newer cloud version available`);
        if (deleted.length) parts.push(`${deleted.length} cached document(s) were removed/deleted in cloud`);
        if (banner) {
          banner.textContent = `${parts.join(". ")}. Review below to update or remove local copies (cloud copies are never overwritten silently).`;
          banner.className = "alert alert-warning";
          banner.classList.remove("hidden");
        }
        if (!silent) showToast(parts.join(". "), "warning");
      } else {
        banner?.classList.add("hidden");
        if (!silent) showToast("All offline documents are up to date with Supabase Cloud.", "success");
      }
    } catch (err) {
      if (!silent) showToast(err.message, "error");
    }
  }

  function renderOfflineSection() {
    const usage = state.offlineUsage;
    const totalEl = document.getElementById("offline-quota-total");
    const usedEl = document.getElementById("offline-quota-used");
    const remEl = document.getElementById("offline-quota-remaining");
    const pctEl = document.getElementById("offline-quota-percent");
    const barEl = document.getElementById("offline-quota-bar");
    const countEl = document.getElementById("offline-doc-count");
    const warnEl = document.getElementById("offline-storage-warning");
    const tableWrap = document.getElementById("offline-storage-table-wrap");
    const grid = document.getElementById("offline-docs-grid");

    if (totalEl) totalEl.textContent = formatBytes(usage.quotaBytes);
    if (usedEl) usedEl.textContent = formatBytes(usage.usedBytes);
    if (remEl) remEl.textContent = formatBytes(usage.remainingBytes);
    if (pctEl) pctEl.textContent = `${usage.percentUsed}% used`;
    if (countEl) countEl.textContent = String(usage.count);

    if (barEl) {
      barEl.style.width = `${usage.percentUsed}%`;
      barEl.classList.toggle("warn", usage.percentUsed >= 80 && usage.percentUsed < 95);
      barEl.classList.toggle("danger", usage.percentUsed >= 95);
    }
    if (warnEl) {
      warnEl.classList.toggle("hidden", usage.percentUsed < 80);
      warnEl.textContent = usage.percentUsed >= 95 ? "Offline Storage Critical" : "Storage Nearly Full";
    }

    const docs = state.offlineDocs || [];
    const remoteSelected = getRemoteOnlyOfflineSelections();

    if (tableWrap) {
      if (!docs.length && !remoteSelected.length) {
        tableWrap.innerHTML =
          '<p style="color: var(--text-muted);">No documents are selected or cached offline yet. In Online Mode, click <strong>Make Available Offline</strong> on any document.</p>';
      } else {
        const localRows = docs
          .map((d) => {
            const statusBadge =
              d.sync_status === "update_available"
                ? `<span class="badge badge-update">Update Available (v${Number(d.cloud_version || d.version)})</span>`
                : d.sync_status === "sync_pending"
                ? '<span class="badge badge-sync-pending">Sync Pending</span>'
                : '<span class="badge badge-offline">Available Offline on This Device</span>';
            const updateBtn =
              d.sync_status === "update_available" && state.isOnline
                ? `<button type="button" class="btn btn-primary btn-sm" data-off-update="${escapeHtml(d.doc_id)}">Update</button>`
                : "";
            return `
              <tr>
                <td><strong>${escapeHtml(d.filename)}</strong><br><small>Cached: ${escapeHtml(formatDate(d.cached_at))}</small></td>
                <td>${escapeHtml(getFileExtensionLabel(d.filename))}</td>
                <td>${escapeHtml(formatBytes(d.file_size))}</td>
                <td>v${Number(d.version || 1)}</td>
                <td>${statusBadge}</td>
                <td>
                  <div style="display: flex; gap: 6px; flex-wrap: wrap;">
                    <button type="button" class="btn btn-primary btn-sm" data-off-open="${escapeHtml(d.doc_id)}">Open</button>
                    ${updateBtn}
                    <button type="button" class="btn btn-danger-outline btn-sm" data-off-remove="${escapeHtml(d.doc_id)}">Remove Offline</button>
                  </div>
                </td>
              </tr>
            `;
          })
          .join("");

        const remoteRows = remoteSelected
          .map((d) => {
            const dlBtn = state.isOnline
              ? `<button type="button" class="btn btn-primary btn-sm" data-off-download="${escapeHtml(d.id)}">Download for Offline</button>`
              : `<button type="button" class="btn btn-secondary btn-sm" disabled>Internet Required</button>`;
            return `
              <tr>
                <td><strong>${escapeHtml(d.filename)}</strong><br><small>Selected on another device</small></td>
                <td>${escapeHtml(getFileExtensionLabel(d.filename))}</td>
                <td>${escapeHtml(formatBytes(d.file_size))}</td>
                <td>v${Number(d.current_version || 1)}</td>
                <td><span class="badge badge-update">Selected for Offline, Download Required</span></td>
                <td>
                  <div style="display: flex; gap: 6px; flex-wrap: wrap;">
                    ${dlBtn}
                    <button type="button" class="btn btn-danger-outline btn-sm" data-off-remove="${escapeHtml(d.id)}">Remove Offline</button>
                  </div>
                </td>
              </tr>
            `;
          })
          .join("");

        tableWrap.innerHTML = `
          <table class="data-table">
            <thead>
              <tr>
                <th>Document</th>
                <th>Type</th>
                <th>Size</th>
                <th>Version</th>
                <th>Status</th>
                <th>Actions</th>
              </tr>
            </thead>
            <tbody>
              ${localRows}${remoteRows}
            </tbody>
          </table>
        `;
        tableWrap.querySelectorAll("[data-off-open]").forEach((btn) => {
          btn.addEventListener("click", () => openOfflineDocumentModal(btn.dataset.offOpen));
        });
        tableWrap.querySelectorAll("[data-off-download]").forEach((btn) => {
          btn.addEventListener("click", () => makeAvailableOffline(btn.dataset.offDownload, btn));
        });
        tableWrap.querySelectorAll("[data-off-remove]").forEach((btn) => {
          btn.addEventListener("click", () => removeOfflineCopy(btn.dataset.offRemove));
        });
        tableWrap.querySelectorAll("[data-off-update]").forEach((btn) => {
          btn.addEventListener("click", () => makeAvailableOffline(btn.dataset.offUpdate, btn));
        });
      }
    }

    if (grid) {
      if (!docs.length && !remoteSelected.length) {
        grid.innerHTML = emptyStateHtml(
          "No Offline Documents Selected",
          "Switch to Online Mode and click 'Make Available Offline' on any document you want to read without internet."
        );
      } else {
        const localCards = docs
          .map((d) => {
            const statusBadge =
              d.sync_status === "update_available"
                ? '<span class="badge badge-update">Update Available</span>'
                : d.sync_status === "sync_pending"
                ? '<span class="badge badge-sync-pending">Sync Pending</span>'
                : '<span class="badge badge-offline">Available Offline on This Device</span>';
            return `
              <article class="doc-card" data-doc-id="${escapeHtml(d.doc_id)}">
                <div class="doc-card-top">
                  <h3 class="doc-title">${escapeHtml(d.filename)}</h3>
                </div>
                <div class="badge-row">
                  ${statusBadge}
                  <span class="badge badge-category">${escapeHtml(d.category || "Other Documents")}</span>
                  <span class="badge badge-cloud-only">${escapeHtml(getFileExtensionLabel(d.filename))}</span>
                  <span class="badge badge-info">v${Number(d.version || 1)}</span>
                </div>
                <div class="doc-meta">
                  <span>Size: ${escapeHtml(formatBytes(d.file_size))}</span>
                  <span>Cached: ${escapeHtml(formatDate(d.cached_at))}</span>
                </div>
                <div class="doc-actions">
                  <button type="button" class="btn btn-primary btn-sm" data-action="open-offline" data-id="${escapeHtml(d.doc_id)}">
                    Open Offline
                  </button>
                  <button type="button" class="btn btn-danger-outline btn-sm" data-action="remove-offline" data-id="${escapeHtml(d.doc_id)}">
                    Remove Offline
                  </button>
                </div>
              </article>
            `;
          })
          .join("");

        const remoteCards = remoteSelected
          .map((d) => {
            const dlBtn = state.isOnline
              ? `<button type="button" class="btn btn-primary btn-sm" data-action="cache-offline" data-id="${escapeHtml(d.id)}">Download for Offline</button>`
              : `<button type="button" class="btn btn-secondary btn-sm" disabled>Requires Internet</button>`;
            return `
              <article class="doc-card" data-doc-id="${escapeHtml(d.id)}">
                <div class="doc-card-top">
                  <h3 class="doc-title">${escapeHtml(d.filename)}</h3>
                </div>
                <div class="badge-row">
                  <span class="badge badge-update">Selected for Offline, Download Required</span>
                  <span class="badge badge-category">${escapeHtml(d.category || "Other Documents")}</span>
                  <span class="badge badge-cloud-only">${escapeHtml(getFileExtensionLabel(d.filename))}</span>
                  <span class="badge badge-info">v${Number(d.current_version || 1)}</span>
                </div>
                <div class="doc-meta">
                  <span>Size: ${escapeHtml(formatBytes(d.file_size))}</span>
                  <span>Synced from your account</span>
                </div>
                <div class="doc-actions">
                  ${dlBtn}
                  <button type="button" class="btn btn-danger-outline btn-sm" data-action="remove-offline" data-id="${escapeHtml(d.id)}">
                    Remove Offline
                  </button>
                </div>
              </article>
            `;
          })
          .join("");

        grid.innerHTML = localCards + remoteCards;
        bindDocumentCardActions(grid);
      }
    }
  }

  function openSummaryModal(docId) {
    const doc = state.documents.find((d) => d.id === docId);
    if (!doc) return;
    state.activeModalDocId = docId;

    document.getElementById("summary-modal-title").textContent = doc.filename;
    document.getElementById("summary-modal-badges").innerHTML = `
      <span class="badge badge-category">${escapeHtml(doc.category)}</span>
      ${
        doc.ai_predicted_category
          ? `<span class="badge badge-info">AI Predicted: ${escapeHtml(doc.ai_predicted_category)}</span>`
          : ""
      }
      ${getStatusBadge(doc)}
    `;
    document.getElementById("summary-modal-text").textContent =
      doc.summary ||
      doc.processing_error ||
      "Summary is not available yet for this document.";
    document.getElementById("summary-modal-category").value = doc.category || "Other Documents";
    document.getElementById("modal-summary").classList.remove("hidden");
  }

  document.getElementById("summary-save-cat-btn")?.addEventListener("click", async () => {
    const docId = state.activeModalDocId;
    if (!docId) return;
    const category = document.getElementById("summary-modal-category").value;
    try {
      await ApiClient.patch(`/api/documents/${encodeURIComponent(docId)}/category`, { category });
      showToast(`Category updated to "${category}".`, "success");
      await loadDocuments();
      openSummaryModal(docId);
    } catch (err) {
      showToast(err.message, "error");
    }
  });

  document.getElementById("summary-reanalyze-btn")?.addEventListener("click", async () => {
    const docId = state.activeModalDocId;
    if (!docId) return;
    document.getElementById("modal-summary").classList.add("hidden");
    await triggerReanalyze(docId);
  });

  async function triggerReanalyze(docId) {
    try {
      await ApiClient.post(`/api/documents/${encodeURIComponent(docId)}/reanalyze`);
      showToast("Document queued for Gemini re-analysis.", "info");
      await loadDocuments();
      startStatusPolling(docId);
    } catch (err) {
      showToast(err.message, "error");
    }
  }

  async function openVersionsModal(docId) {
    const doc = state.documents.find((d) => d.id === docId);
    state.activeModalDocId = docId;
    document.getElementById("versions-modal-title").textContent = `Version Backups: ${
      doc ? doc.filename : ""
    }`;
    const container = document.getElementById("versions-table-container");
    container.innerHTML = "<p>Loading cloud backup versions...</p>";
    document.getElementById("modal-versions").classList.remove("hidden");

    try {
      const data = await ApiClient.get(`/api/documents/${encodeURIComponent(docId)}/versions`);
      const versions = data.versions || [];
      if (!versions.length) {
        container.innerHTML = "<p>No version snapshots recorded yet.</p>";
        return;
      }

      container.innerHTML = `
        <table class="data-table">
          <thead>
            <tr>
              <th>Version</th>
              <th>File &amp; Size</th>
              <th>Backup Note</th>
              <th>SHA-256 Checksum</th>
              <th>Created</th>
              <th>Action</th>
            </tr>
          </thead>
          <tbody>
            ${versions
              .map(
                (v) => `
              <tr>
                <td><strong>v${Number(v.version_number)}</strong></td>
                <td>${escapeHtml(v.filename)}<br><small>${escapeHtml(formatBytes(v.file_size))}</small></td>
                <td>${escapeHtml(v.change_note || "Backup snapshot")}</td>
                <td><code style="font-size: 0.78rem;">${escapeHtml(
                  (v.checksum_sha256 || "").slice(0, 14)
                )}...</code></td>
                <td>${escapeHtml(formatDate(v.created_at))}</td>
                <td>
                  ${
                    doc && Number(doc.current_version) === Number(v.version_number)
                      ? '<span class="badge badge-success">Active</span>'
                      : `<button type="button" class="btn btn-secondary btn-sm" data-restore-ver="${Number(
                          v.version_number
                        )}">Restore</button>`
                  }
                </td>
              </tr>
            `
              )
              .join("")}
          </tbody>
        </table>
      `;

      container.querySelectorAll("[data-restore-ver]").forEach((btn) => {
        btn.addEventListener("click", async () => {
          const verNum = Number(btn.dataset.restoreVer);
          btn.disabled = true;
          btn.textContent = "Restoring...";
          try {
            const res = await ApiClient.post(
              `/api/documents/${encodeURIComponent(docId)}/versions/${verNum}/restore`
            );
            showToast(res.message, "success");
            document.getElementById("modal-versions").classList.add("hidden");
            await loadDocuments();
            startStatusPolling(docId);
          } catch (err) {
            showToast(err.message, "error");
            btn.disabled = false;
            btn.textContent = "Restore";
          }
        });
      });
    } catch (err) {
      container.innerHTML = `<div class="alert alert-error">${escapeHtml(err.message)}</div>`;
    }
  }

  document.getElementById("versions-upload-new-btn")?.addEventListener("click", () => {
    const docId = state.activeModalDocId;
    document.getElementById("modal-versions").classList.add("hidden");
    switchSection("upload");
    if (docId) {
      targetDocSelect.value = docId;
      changeNoteGroup.classList.remove("hidden");
    }
  });

  async function moveToRecycleBin(docId) {
    if (!window.confirm("Move this document to the Recycle Bin? You can recover it before retention expiry.")) {
      return;
    }
    try {
      const res = await ApiClient.delete(`/api/documents/${encodeURIComponent(docId)}`);
      showToast(res.message, "success");
      await loadDocuments();
    } catch (err) {
      showToast(err.message, "error");
    }
  }

  // Search (Full-Text & Semantic)
  const searchTabs = document.querySelectorAll(".search-tab[data-search-mode]");
  const searchInput = document.getElementById("search-query-input");
  const searchCatFilter = document.getElementById("search-category-filter");
  const semanticExamples = document.getElementById("semantic-examples");
  const searchResultsContainer = document.getElementById("search-results-container");

  function setSearchMode(mode) {
    state.searchMode = mode;
    searchTabs.forEach((tab) => tab.classList.toggle("active", tab.dataset.searchMode === mode));
    const isSemantic = mode === "semantic";
    semanticExamples.classList.toggle("hidden", !isSemantic);
    searchCatFilter.classList.toggle("hidden", isSemantic);
    searchInput.placeholder = isSemantic
      ? "Ask a natural-language question (e.g. Find the document that contains my college fee payment information)..."
      : "Enter exact words or phrase inside your PDFs (e.g. Cloud Computing)...";
  }

  searchTabs.forEach((tab) => {
    tab.addEventListener("click", () => setSearchMode(tab.dataset.searchMode));
  });

  document.querySelectorAll("[data-example]").forEach((chip) => {
    chip.addEventListener("click", () => {
      searchInput.value = chip.dataset.example;
      executeSearch();
    });
  });

  document.getElementById("topbar-search-form")?.addEventListener("submit", (e) => {
    e.preventDefault();
    const q = document.getElementById("topbar-search-input").value.trim();
    if (!q) return;
    switchSection("search");
    setSearchMode("fulltext");
    searchInput.value = q;
    executeSearch();
  });

  document.getElementById("search-form")?.addEventListener("submit", (e) => {
    e.preventDefault();
    executeSearch();
  });

  async function executeSearch() {
    const query = searchInput.value.trim();
    if (!query) {
      showToast("Please enter a search query.", "warning");
      return;
    }

    searchResultsContainer.innerHTML = `<div class="panel"><p>Searching your cloud documents...</p></div>`;

    try {
      if (state.searchMode === "fulltext") {
        const cat = encodeURIComponent(searchCatFilter.value);
        const data = await ApiClient.get(
          `/api/search/fulltext?q=${encodeURIComponent(query)}&category=${cat}`
        );
        renderFullTextResults(data.results || [], query);
      } else {
        const data = await ApiClient.post("/api/search/semantic", { query });
        renderSemanticResults(data.results || [], query);
      }
    } catch (err) {
      searchResultsContainer.innerHTML = `<div class="alert alert-error">${escapeHtml(err.message)}</div>`;
    }
  }

  function renderFullTextResults(results, query) {
    if (!results.length) {
      searchResultsContainer.innerHTML = emptyStateHtml(
        "No matching documents found",
        `No documents contained "${query}" inside their extracted PDF text, summary, or filename.`
      );
      return;
    }

    searchResultsContainer.innerHTML = results
      .map((item) => {
        const snippetsHtml = (item.snippets || [])
          .map((s) => `<div class="search-snippet">${s}</div>`)
          .join("");
        return `
          <div class="search-result-card">
            <div class="panel-header" style="margin-bottom: 8px;">
              <div>
                <h3 style="font-size: 1.06rem;">${escapeHtml(item.filename)}</h3>
                <div class="badge-row" style="margin-top: 6px;">
                  <span class="badge badge-category">${escapeHtml(item.category)}</span>
                  <span class="badge badge-success">${Number(item.match_count || 1)} match(es)</span>
                  <span class="badge badge-info">${Number(item.page_count || 0)} page(s)</span>
                </div>
              </div>
              <div style="display: flex; gap: 8px;">
                <button type="button" class="btn btn-primary btn-sm" data-sr-view="${escapeHtml(item.id)}">View PDF</button>
                <a href="/api/documents/${encodeURIComponent(item.id)}/file?download=1" class="btn btn-secondary btn-sm">Download</a>
              </div>
            </div>
            ${snippetsHtml || `<p>${escapeHtml(item.summary || "Matched in document metadata.")}</p>`}
          </div>
        `;
      })
      .join("");

    searchResultsContainer.querySelectorAll("[data-sr-view]").forEach((btn) => {
      btn.addEventListener("click", () => openPdfModal(btn.dataset.srView));
    });
  }

  function renderSemanticResults(results, query) {
    if (!results.length) {
      searchResultsContainer.innerHTML = emptyStateHtml(
        "No semantically relevant documents found",
        `Try rephrasing "${query}" or upload documents with selectable text so vector embeddings can be indexed.`
      );
      return;
    }

    searchResultsContainer.innerHTML = results
      .map((item) => {
        const excerptsHtml = (item.excerpts || [])
          .map(
            (ex) => `
            <div class="search-snippet">
              <div style="font-size: 0.8rem; font-weight: 700; color: var(--accent-primary); margin-bottom: 4px;">
                Page ${Number(ex.page_number || 1)} &bull; ${Number(ex.similarity_percent)}% semantic match
              </div>
              <div>${escapeHtml(ex.text)}</div>
            </div>
          `
          )
          .join("");

        return `
          <div class="search-result-card">
            <div class="panel-header" style="margin-bottom: 8px;">
              <div>
                <h3 style="font-size: 1.06rem;">${escapeHtml(item.filename)}</h3>
                <div class="badge-row" style="margin-top: 6px;">
                  <span class="badge badge-category">${escapeHtml(item.category)}</span>
                  <span class="badge badge-success">${Number(item.similarity_percent)}% Relevance</span>
                </div>
              </div>
              <div style="display: flex; gap: 8px;">
                <button type="button" class="btn btn-primary btn-sm" data-sr-view="${escapeHtml(item.id)}">View PDF</button>
                <a href="/api/documents/${encodeURIComponent(item.id)}/file?download=1" class="btn btn-secondary btn-sm">Download</a>
              </div>
            </div>
            ${excerptsHtml}
          </div>
        `;
      })
      .join("");

    searchResultsContainer.querySelectorAll("[data-sr-view]").forEach((btn) => {
      btn.addEventListener("click", () => openPdfModal(btn.dataset.srView));
    });
  }

  // Recycle Bin & Recovery
  async function loadRecycleBin() {
    const container = document.getElementById("recycle-bin-list");
    container.innerHTML = "<p>Loading Recycle Bin...</p>";
    try {
      const data = await ApiClient.get("/api/documents/recycle-bin");
      const items = data.documents || [];
      if (!items.length) {
        container.innerHTML = emptyStateHtml(
          "Recycle Bin is empty",
          "Deleted documents appear here and remain recoverable until your retention window expires."
        );
        return;
      }

      container.innerHTML = `
        <table class="data-table">
          <thead>
            <tr>
              <th>Document</th>
              <th>Category</th>
              <th>Size</th>
              <th>Deleted On</th>
              <th>Scheduled Purge</th>
              <th>Actions</th>
            </tr>
          </thead>
          <tbody>
            ${items
              .map(
                (doc) => `
              <tr>
                <td><strong>${escapeHtml(doc.filename)}</strong><br><small>v${Number(
                  doc.current_version || 1
                )}</small></td>
                <td><span class="badge badge-category">${escapeHtml(doc.category)}</span></td>
                <td>${escapeHtml(formatBytes(doc.file_size))}</td>
                <td>${escapeHtml(formatDate(doc.deleted_at))}</td>
                <td>${escapeHtml(formatDate(doc.purge_after))}</td>
                <td>
                  <div style="display: flex; gap: 6px; flex-wrap: wrap;">
                    <button type="button" class="btn btn-primary btn-sm" data-rb-restore="${escapeHtml(
                      doc.id
                    )}">Restore</button>
                    <button type="button" class="btn btn-danger btn-sm" data-rb-purge="${escapeHtml(
                      doc.id
                    )}">Delete Forever</button>
                  </div>
                </td>
              </tr>
            `
              )
              .join("")}
          </tbody>
        </table>
      `;

      container.querySelectorAll("[data-rb-restore]").forEach((btn) => {
        btn.addEventListener("click", async () => {
          await ApiClient.post(`/api/documents/${encodeURIComponent(btn.dataset.rbRestore)}/restore`);
          showToast("Document restored to My Documents.", "success");
          await loadRecycleBin();
          await loadDocuments();
        });
      });

      container.querySelectorAll("[data-rb-purge]").forEach((btn) => {
        btn.addEventListener("click", async () => {
          if (!window.confirm("Permanently delete this document and all its cloud backups? This cannot be undone.")) {
            return;
          }
          await ApiClient.delete(`/api/documents/${encodeURIComponent(btn.dataset.rbPurge)}/permanent`);
          showToast("Document and cloud backups permanently deleted.", "success");
          await loadRecycleBin();
          await loadDocuments();
        });
      });
    } catch (err) {
      container.innerHTML = `<div class="alert alert-error">${escapeHtml(err.message)}</div>`;
    }
  }

  document.getElementById("purge-expired-btn")?.addEventListener("click", async () => {
    try {
      const res = await ApiClient.post("/api/documents/recycle-bin/purge-expired");
      showToast(res.message, "success");
      await loadRecycleBin();
      await loadDocuments();
    } catch (err) {
      showToast(err.message, "error");
    }
  });

  // Profile & Settings
  async function loadSettings() {
    try {
      const data = await ApiClient.get("/api/settings");
      document.getElementById("settings-email").value = data.profile?.email || "";
      document.getElementById("settings-full-name").value = data.profile?.full_name || "";
      document.getElementById("settings-retention-days").value = Number(data.retention_days || 30);
      document.getElementById("settings-auto-backup").checked = Boolean(data.auto_backup);

      const st = data.storage || {};
      const used = Number(st.total_used_bytes || 0);
      const quota = Math.max(1, Number(st.quota_bytes || 524288000));
      const pct = Math.min(100, Math.round((used / quota) * 100));

      document.getElementById("settings-storage-summary").innerHTML = `
        <p><strong>Total Used:</strong> ${escapeHtml(formatBytes(used))} of ${escapeHtml(
        formatBytes(quota)
      )} (${pct}%)</p>
        <div class="progress-track" style="margin: 10px 0;">
          <div class="progress-fill" style="width: ${pct}%;"></div>
        </div>
        <p style="font-size: 0.88rem; color: var(--text-muted);">
          Active Documents: ${escapeHtml(formatBytes(st.active_bytes))} &bull;
          Recycle Bin Backups: ${escapeHtml(formatBytes(st.recycle_bin_bytes))}
        </p>
      `;
    } catch (err) {
      showToast(err.message, "error");
    }
  }

  document.getElementById("settings-form")?.addEventListener("submit", async (e) => {
    e.preventDefault();
    try {
      const payload = {
        full_name: document.getElementById("settings-full-name").value.trim(),
        retention_days: Number(document.getElementById("settings-retention-days").value),
        auto_backup: document.getElementById("settings-auto-backup").checked,
      };
      const res = await ApiClient.put("/api/settings", payload);
      showToast(res.message, "success");
    } catch (err) {
      showToast(err.message, "error");
    }
  });

  document.getElementById("password-form")?.addEventListener("submit", async (e) => {
    e.preventDefault();
    const new_password = document.getElementById("settings-new-password").value;
    try {
      const res = await ApiClient.post("/api/auth/change-password", { new_password });
      document.getElementById("settings-new-password").value = "";
      showToast(res.message, "success");
    } catch (err) {
      showToast(err.message, "error");
    }
  });

  // Initial Load (Dual-Mode bootstrap)
  (async function bootstrap() {
    registerServiceWorker();
    updateNetworkIndicator();
    if (window.OfflineVault && state.userId) {
      await window.OfflineVault.enforceAccountIsolation(state.userId);
      await refreshOfflineVaultState();
    }
    if (navigator.onLine) {
      state.accessMode = "online";
      applyAccessModeUI();
      await loadDocuments();
      await runSyncCheck(true);
    } else {
      state.accessMode = "offline";
      applyAccessModeUI();
    }
  })();
});
