/* Shared HTTP client and formatting utilities */

const ApiClient = {
  async request(url, options = {}) {
    const config = {
      credentials: "same-origin",
      ...options,
    };
    if (config.body && !(config.body instanceof FormData) && !config.headers) {
      config.headers = { "Content-Type": "application/json" };
    }

    const response = await fetch(url, config);
    const contentType = response.headers.get("content-type") || "";
    const payload = contentType.includes("application/json")
      ? await response.json()
      : { error: await response.text() };

    if (!response.ok) {
      const err = new Error(payload.error || `Request failed (${response.status})`);
      err.status = response.status;
      throw err;
    }
    return payload;
  },

  get(url) {
    return this.request(url, { method: "GET" });
  },

  post(url, data = {}) {
    return this.request(url, {
      method: "POST",
      body: data instanceof FormData ? data : JSON.stringify(data),
    });
  },

  patch(url, data = {}) {
    return this.request(url, {
      method: "PATCH",
      body: JSON.stringify(data),
    });
  },

  put(url, data = {}) {
    return this.request(url, {
      method: "PUT",
      body: JSON.stringify(data),
    });
  },

  delete(url) {
    return this.request(url, { method: "DELETE" });
  },
};

function escapeHtml(text) {
  const div = document.createElement("div");
  div.textContent = text == null ? "" : String(text);
  return div.innerHTML;
}

function formatBytes(bytes) {
  const num = Number(bytes) || 0;
  if (num < 1024) return `${num} B`;
  if (num < 1024 * 1024) return `${(num / 1024).toFixed(1)} KB`;
  if (num < 1024 * 1024 * 1024) return `${(num / (1024 * 1024)).toFixed(2)} MB`;
  return `${(num / (1024 * 1024 * 1024)).toFixed(2)} GB`;
}

function formatDate(isoString) {
  if (!isoString) return "—";
  const d = new Date(isoString);
  if (Number.isNaN(d.getTime())) return isoString;
  return d.toLocaleDateString(undefined, {
    year: "numeric",
    month: "short",
    day: "numeric",
    hour: "2-digit",
    minute: "2-digit",
  });
}
