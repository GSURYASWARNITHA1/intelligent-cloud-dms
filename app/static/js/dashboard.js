/* Main Dashboard Controller for Intelligent Cloud DMS */

document.addEventListener("DOMContentLoaded", () => {
  const state = {
    documents: [],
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
    pollTimers: new Map(),
  };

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
    sections.forEach((sec) => {
      sec.classList.toggle("hidden", sec.id !== `section-${sectionName}`);
    });
    navItems.forEach((item) => {
      item.classList.toggle("active", item.dataset.section === sectionName);
    });
    if (sidebar.classList.contains("open")) {
      sidebar.classList.remove("open");
    }

    if (sectionName === "recycle-bin") loadRecycleBin();
    if (sectionName === "settings") loadSettings();
  }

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

  // Document Card Builder (Hover displays saved DB summary without calling Gemini)
  function renderDocumentCard(doc) {
    const summaryText =
      doc.summary ||
      (doc.ocr_required
        ? "Scanned PDF detected — no selectable text found. OCR is required before AI summarization."
        : doc.processing_status === "failed"
        ? doc.processing_error || "AI analysis encountered an error."
        : "Processing PDF text and generating AI summary...");

    const categoryBadge = `<span class="badge badge-category">${escapeHtml(
      doc.category || "Other Documents"
    )}</span>`;
    const versionBadge = `<span class="badge badge-info">v${Number(
      doc.current_version || 1
    )}</span>`;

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
            View PDF
          </button>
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
      renderRecentDocuments();
      renderMyDocuments();
      renderCategoriesSection();
      renderSummariesSection();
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
    if (!file.name.toLowerCase().endsWith(".pdf")) {
      uploadStatusBox.textContent = "Only PDF files (.pdf) are supported.";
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

  // Modals: PDF Viewer, AI Summary, Versions
  function openPdfModal(docId) {
    const doc = state.documents.find((d) => d.id === docId);
    document.getElementById("pdf-modal-title").textContent = doc ? doc.filename : "PDF Preview";
    document.getElementById("pdf-modal-frame").src = `/api/documents/${encodeURIComponent(docId)}/file`;
    document.getElementById("pdf-modal-download").href = `/api/documents/${encodeURIComponent(
      docId
    )}/file?download=1`;
    document.getElementById("modal-pdf-viewer").classList.remove("hidden");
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

  // Initial Load
  loadDocuments();
});
