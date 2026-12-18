"""Headless Chrome visual, contrast, and responsive UI audit using Playwright."""

from __future__ import annotations

import json
import os
import sys
import threading
from pathlib import Path
from types import SimpleNamespace

from playwright.sync_api import sync_playwright
from werkzeug.serving import make_server

PROJECT_ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(PROJECT_ROOT))

from app import create_app
from app.config import AppConfig

SCREENSHOT_DIR = Path(
    os.environ.get(
        "UI_SCREENSHOT_DIR",
        str(PROJECT_ROOT / "tests" / "ui_screenshots"),
    )
)
SCREENSHOT_DIR.mkdir(parents=True, exist_ok=True)


SAMPLE_DOCS = [
    {
        "id": "11111111-1111-1111-1111-111111111111",
        "filename": "Semester_6_Fee_Receipt.pdf",
        "file_size": 245760,
        "page_count": 2,
        "ocr_required": False,
        "processing_status": "completed",
        "processing_error": None,
        "category": "Invoices",
        "ai_predicted_category": "Invoices",
        "category_manually_edited": False,
        "summary": "Official university tuition and laboratory fee receipt for Semester 6 totaling Rs 48,500 paid on 12 Aug 2026.",
        "current_version": 2,
        "is_deleted": False,
        "deleted_at": None,
        "purge_after": None,
        "created_at": "2026-12-15T10:30:00Z",
        "updated_at": "2026-12-15T10:31:00Z",
    },
    {
        "id": "22222222-2222-2222-2222-222222222222",
        "filename": "Cloud_Computing_Survey_Paper.pdf",
        "file_size": 1480000,
        "page_count": 11,
        "ocr_required": False,
        "processing_status": "completed",
        "processing_error": None,
        "category": "Research Papers",
        "ai_predicted_category": "Research Papers",
        "category_manually_edited": False,
        "summary": "IEEE survey examining multi-tenant cloud storage, PostgreSQL row-level security, and semantic vector retrieval.",
        "current_version": 1,
        "is_deleted": False,
        "deleted_at": None,
        "purge_after": None,
        "created_at": "2026-12-16T09:15:00Z",
        "updated_at": "2026-12-16T09:16:00Z",
    },
]


CONTRAST_CHECK_JS = """
() => {
  function parseRgb(str) {
    const m = str.match(/rgba?\\((\\d+),\\s*(\\d+),\\s*(\\d+)(?:,\\s*([\\d.]+))?\\)/);
    if (!m) return null;
    return { r: Number(m[1]), g: Number(m[2]), b: Number(m[3]), a: m[4] !== undefined ? Number(m[4]) : 1 };
  }
  function relLum({ r, g, b }) {
    const f = (c) => {
      const s = c / 255;
      return s <= 0.03928 ? s / 12.92 : Math.pow((s + 0.055) / 1.055, 2.4);
    };
    return 0.2126 * f(r) + 0.7152 * f(g) + 0.0722 * f(b);
  }
  function contrastRatio(fg, bg) {
    const l1 = relLum(fg);
    const l2 = relLum(bg);
    return (Math.max(l1, l2) + 0.05) / (Math.min(l1, l2) + 0.05);
  }
  function getEffectiveBg(el) {
    let cur = el;
    while (cur) {
      const cs = getComputedStyle(cur);
      const bg = parseRgb(cs.backgroundColor);
      if (bg && bg.a > 0.1) return bg;
      cur = cur.parentElement;
    }
    return { r: 255, g: 255, b: 255, a: 1 };
  }

  const issues = [];
  const walker = document.createTreeWalker(document.body, NodeFilter.SHOW_TEXT);
  let node;
  while ((node = walker.nextNode())) {
    if (!node.textContent || !node.textContent.trim()) continue;
    const el = node.parentElement;
    if (!el) continue;
    const rect = el.getBoundingClientRect();
    if (rect.width === 0 || rect.height === 0) continue;
    const cs = getComputedStyle(el);
    if (cs.visibility === 'hidden' || cs.display === 'none' || Number(cs.opacity) < 0.2) continue;
    const fg = parseRgb(cs.color);
    const bg = getEffectiveBg(el);
    if (!fg || !bg) continue;
    const ratio = contrastRatio(fg, bg);
    const fontSize = parseFloat(cs.fontSize);
    const isLarge = fontSize >= 24 || (fontSize >= 18.66 && Number(cs.fontWeight) >= 700);
    const minRatio = isLarge ? 3.0 : 4.5;
    if (ratio < minRatio) {
      issues.push({
        text: node.textContent.trim().slice(0, 60),
        tag: el.tagName,
        className: el.className,
        ratio: Number(ratio.toFixed(2)),
        fg: cs.color,
        bg: `rgb(${bg.r}, ${bg.g}, ${bg.b})`,
      });
    }
  }
  const horizontalOverflow = document.documentElement.scrollWidth > window.innerWidth + 2;
  return { issues, horizontalOverflow };
}
"""


def run_audit() -> None:
    cfg = AppConfig(
        flask_secret_key="ui-audit-secret",
        flask_env="development",
        port=5059,
        supabase_url="",
        supabase_anon_key="",
        supabase_service_role_key="",
        supabase_storage_bucket="documents",
        gemini_api_key="",
        gemini_model="gemini-2.5-flash",
        gemini_embedding_model="gemini-embedding-001",
        gemini_embedding_dim=768,
        max_upload_size_bytes=25 * 1024 * 1024,
        default_retention_days=30,
        default_storage_quota_bytes=500 * 1024 * 1024,
    )
    app = create_app(cfg)

    @app.route("/__audit_login")
    def audit_login():
        from flask import redirect, session
        session["user_id"] = "audit-user"
        session["email"] = "student@university.edu"
        return redirect("/")

    server = make_server("127.0.0.1", 5059, app)
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()

    try:
        with sync_playwright() as p:
            browser = p.chromium.launch(channel="chrome", headless=True)
            context = browser.new_context(viewport={"width": 1440, "height": 900})
            page = context.new_page()

            # Intercept API calls so dashboard renders realistic structured data in browser
            def handle_api(route):
                url = route.request.url
                if url.endswith("/api/documents"):
                    return route.fulfill(
                        status=200,
                        content_type="application/json",
                        body=json.dumps(
                            {
                                "documents": SAMPLE_DOCS,
                                "stats": {
                                    "total_documents": 2,
                                    "recycle_bin_count": 1,
                                    "storage_used_bytes": 1725760,
                                    "storage_quota_bytes": 524288000,
                                    "category_counts": {
                                        "Educational Certificates": 0,
                                        "Resumes": 0,
                                        "Invoices": 1,
                                        "Bank Statements": 0,
                                        "Government Documents": 0,
                                        "Research Papers": 1,
                                        "Other Documents": 0,
                                    },
                                },
                            }
                        ),
                    )
                if "/api/documents/recycle-bin" in url:
                    return route.fulfill(
                        status=200,
                        content_type="application/json",
                        body=json.dumps(
                            {
                                "documents": [
                                    {
                                        "id": "33333333-3333-3333-3333-333333333333",
                                        "filename": "Old_Lab_Manual.pdf",
                                        "category": "Other Documents",
                                        "file_size": 310200,
                                        "current_version": 1,
                                        "deleted_at": "2026-12-14T12:00:00Z",
                                        "purge_after": "2027-01-13T12:00:00Z",
                                    }
                                ]
                            }
                        ),
                    )
                if "/api/settings" in url:
                    return route.fulfill(
                        status=200,
                        content_type="application/json",
                        body=json.dumps(
                            {
                                "profile": {
                                    "user_id": "audit-user",
                                    "email": "student@university.edu",
                                    "full_name": "Aarav Sharma",
                                },
                                "retention_days": 30,
                                "auto_backup": True,
                                "storage": {
                                    "active_bytes": 1725760,
                                    "recycle_bin_bytes": 310200,
                                    "total_used_bytes": 2035960,
                                    "quota_bytes": 524288000,
                                },
                            }
                        ),
                    )
                if "/api/search/fulltext" in url:
                    return route.fulfill(
                        status=200,
                        content_type="application/json",
                        body=json.dumps(
                            {
                                "results": [
                                    {
                                        "id": SAMPLE_DOCS[1]["id"],
                                        "filename": SAMPLE_DOCS[1]["filename"],
                                        "category": "Research Papers",
                                        "match_count": 2,
                                        "page_count": 11,
                                        "snippets": [
                                            "...modern <mark>Cloud Computing</mark> architectures rely on isolated storage..."
                                        ],
                                    }
                                ]
                            }
                        ),
                    )
                return route.continue_()

            page.route("**/api/**", handle_api)

            report = {}

            # 1. Login Page
            page.goto("http://127.0.0.1:5059/login", wait_until="networkidle")
            report["login"] = page.evaluate(CONTRAST_CHECK_JS)
            page.screenshot(path=str(SCREENSHOT_DIR / "01_login.png"), full_page=True)

            # 2. Register Page
            page.goto("http://127.0.0.1:5059/register", wait_until="networkidle")
            report["register"] = page.evaluate(CONTRAST_CHECK_JS)
            page.screenshot(path=str(SCREENSHOT_DIR / "02_register.png"), full_page=True)

            # 3. Dashboard + all sections
            page.goto("http://127.0.0.1:5059/__audit_login", wait_until="networkidle")
            page.wait_for_selector("#recent-docs-grid .doc-card")

            # Hover over first card to test hover summary popover visibility & contrast
            page.hover("#recent-docs-grid .doc-card")
            report["dashboard_with_hover"] = page.evaluate(CONTRAST_CHECK_JS)
            page.screenshot(path=str(SCREENSHOT_DIR / "03_dashboard.png"), full_page=True)

            for sec in ["upload", "documents", "categories", "summaries", "search", "recycle-bin", "settings"]:
                page.click(f'.nav-item[data-section="{sec}"]')
                page.wait_for_timeout(150)
                if sec == "search":
                    page.fill("#search-query-input", "Cloud Computing")
                    page.click("#search-submit-btn")
                    page.wait_for_selector(".search-result-card")
                report[f"section_{sec}"] = page.evaluate(CONTRAST_CHECK_JS)
                page.screenshot(path=str(SCREENSHOT_DIR / f"04_{sec}.png"), full_page=True)

            # 4. Open Summary modal to verify modal contrast
            page.click('.nav-item[data-section="documents"]')
            page.wait_for_timeout(150)
            page.click('#my-docs-grid [data-action="summary"]')
            page.mouse.move(10, 10)
            page.wait_for_timeout(150)
            report["modal_summary"] = page.evaluate(CONTRAST_CHECK_JS)
            page.screenshot(path=str(SCREENSHOT_DIR / "04_modal_summary.png"), full_page=True)
            page.click('[data-close-modal="modal-summary"]')

            # 5. Mobile responsive check (390x844)
            page.set_viewport_size({"width": 390, "height": 844})
            page.click('#mobile-menu-btn')
            page.wait_for_timeout(200)
            page.click('.nav-item[data-section="dashboard"]')
            page.wait_for_timeout(250)
            report["mobile_dashboard"] = page.evaluate(CONTRAST_CHECK_JS)
            page.screenshot(path=str(SCREENSHOT_DIR / "05_mobile_dashboard.png"), full_page=True)

            browser.close()
            print(json.dumps(report, indent=2))
    finally:
        server.shutdown()


if __name__ == "__main__":
    run_audit()
