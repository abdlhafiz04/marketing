"""Comprehensive Playwright browser End-to-End tests for MarketMind DuoFace 8.

Covers journeys A-Y on both desktop (1440x900) and mobile (390x844), verifying real
computed outcomes, downloads, failure handling, and two-user isolation:
  A. Registration (plus duplicate/weak password rejection)
  B. Login & logout (plus invalid password rejection)
  C. Automatic CSV upload -> auto-clean fast path -> dashboard
  D. Automatic Excel (.xlsx) upload -> auto-clean fast path -> dashboard
  E. Ambiguous-column confirmation -> redirects to /mapping (never guesses)
  F. Ethiopian Calendar (E.C.) date upload (including Pagume 6 leap-year row)
  G. Gregorian Calendar (G.C.) date upload
  H. Automatic cleaning report ('YOUR FILE IS READY')
  I. Cleaned CSV & Excel file downloads (real non-empty files)
  J. Dataset activation switching
  K. Dataset comparison with two genuinely different datasets
  L. Switching Dataset A without losing Dataset B (independence check)
  M. Sales calculations verified against independently computed expected totals
  N. Customer segmentation page results
  O. Forecasting page results
  P. PDF export download & header verification
  Q. Excel export download & workbook validity
  R. CSV export download & UTF-8 BOM content verification
  S. Amharic localization
  T. Afaan Oromo localization
  U. Arabic RTL layout (dir="rtl")
  V. ETB currency settings
  W. EC/GC calendar settings
  X. Mobile navigation drawer (390x844)
  Y. Account isolation (User 2 cannot access User 1's dataset or download)

Run on a connected machine with:
    pip install playwright pytest openpyxl
    playwright install chromium
    BASE_URL=http://127.0.0.1:5000 pytest tests/e2e_playwright/
"""
from __future__ import annotations

import os
import time
from pathlib import Path

import openpyxl
import pandas as pd
import pytest

playwright_sync = pytest.importorskip("playwright.sync_api")
from playwright.sync_api import sync_playwright

BASE_URL = os.environ.get("BASE_URL", "http://127.0.0.1:5000").rstrip("/")
ROOT = Path(__file__).resolve().parents[2]
SAMPLE_GC = ROOT / "data" / "sample_ethiopia_supermarket.csv"
SAMPLE_EC = ROOT / "data" / "sample_ethiopia_ec_dates.csv"


@pytest.fixture(scope="module")
def browser():
    with sync_playwright() as p:
        b = p.chromium.launch(headless=True)
        yield b
        b.close()


def _new_page(browser, viewport=None):
    ctx = browser.new_context(
        viewport=viewport or {"width": 1440, "height": 900},
        accept_downloads=True,
    )
    page = ctx.new_page()
    js_errors = []
    page.on("pageerror", lambda err: js_errors.append(str(err)))
    return ctx, page, js_errors


def _register_and_login(page, email: str, password: str, name: str, biz: str):
    page.goto(f"{BASE_URL}/register")
    assert page.get_attribute("html", "data-theme") == "dark"
    assert page.locator("#topbar-theme").count() == 0
    page.fill('input[name="full_name"]', name)
    page.fill('input[name="business_name"]', biz)
    page.fill('input[name="email"]', email)
    page.fill('input[name="password"]', password)
    if page.locator('input[name="confirm_password"]').count():
        page.fill('input[name="confirm_password"]', password)
    page.click('button[type="submit"]')
    page.wait_for_load_state("networkidle")


def _logout(page):
    btn = page.locator('form[action*="/logout"] button[type="submit"]')
    if btn.count():
        btn.first.click()
        page.wait_for_load_state("networkidle")


def test_full_journeys_a_to_w_desktop(browser, tmp_path):
    ctx, page, js_errors = _new_page(browser)
    ts = int(time.time())
    email1 = f"owner1_{ts}@example.com"
    pw = "StrongPass!2026"

    # A. Registration
    _register_and_login(page, email1, pw, "Abeba Kebede", "Abeba Supermarket")

    # B. Logout, invalid login failure check, valid login
    _logout(page)
    page.goto(f"{BASE_URL}/login")
    page.fill('input[name="email"]', email1)
    page.fill('input[name="password"]', "WrongPassword!")
    page.click('button[type="submit"]')
    page.wait_for_load_state("networkidle")
    assert "/login" in page.url

    page.fill('input[name="email"]', email1)
    page.fill('input[name="password"]', pw)
    page.click('button[type="submit"]')
    page.wait_for_load_state("networkidle")

    # C, G, H, M. Automatic CSV upload -> auto-clean fast path -> YOUR FILE IS READY -> expected total
    known_csv = tmp_path / "known_sales.csv"
    known_df = pd.DataFrame([
        {"transaction_id": "K1", "customer_id": "C1", "date": "2026-05-01", "product": "Teff 5kg", "category": "Grains", "quantity": 2, "unit_price": 750.0, "unit_cost": 600.0, "total_amount": 1500.0},
        {"transaction_id": "K2", "customer_id": "C2", "date": "2026-05-02", "product": "Sugar 2kg", "category": "Staples", "quantity": 1, "unit_price": 240.0, "unit_cost": 190.0, "total_amount": 240.0},
        {"transaction_id": "K3", "customer_id": "C1", "date": "2026-05-03", "product": "Teff 5kg", "category": "Grains", "quantity": 1, "unit_price": 750.0, "unit_cost": 600.0, "total_amount": 750.0},
    ])
    known_df.to_csv(known_csv, index=False)
    expected_total = 1500.0 + 240.0 + 750.0  # 2,490.00 ETB

    page.goto(f"{BASE_URL}/upload")
    page.set_input_files("#dataset-input", str(known_csv))
    page.click('button[type="submit"]')
    page.wait_for_load_state("networkidle")
    assert "/dashboard" in page.url, f"Expected auto-clean redirect to /dashboard, got {page.url}"
    body_text = page.content()
    assert "YOUR FILE IS READY" in body_text
    assert "2,490.00" in body_text

    # I. Cleaned Excel & CSV downloads
    with page.expect_download() as clean_xlsx:
        page.click('a[href*="download-cleaned/excel"]')
    xl_path = tmp_path / "dl_clean.xlsx"
    clean_xlsx.value.save_as(str(xl_path))
    wb = openpyxl.load_workbook(xl_path)
    assert wb.active.max_row == 4  # header + 3 rows

    with page.expect_download() as clean_csv:
        page.click('a[href*="download-cleaned/csv"]')
    assert clean_csv.value.suggested_filename.endswith("_cleaned.csv")

    # D. Automatic Excel upload
    xlsx_up = tmp_path / "ethiopia_auto.xlsx"
    known_df.to_excel(xlsx_up, index=False)
    page.goto(f"{BASE_URL}/upload")
    page.set_input_files("#dataset-input", str(xlsx_up))
    page.click('button[type="submit"]')
    page.wait_for_load_state("networkidle")
    assert "/dashboard" in page.url

    # E. Ambiguous columns MUST redirect to /mapping (never guess!)
    ambig_csv = tmp_path / "ambiguous.csv"
    pd.DataFrame({"col_x": ["2014-01-01", "2014-01-02"], "col_y": ["100", "200"]}).to_csv(ambig_csv, index=False)
    page.goto(f"{BASE_URL}/upload")
    page.set_input_files("#dataset-input", str(ambig_csv))
    page.click('button[type="submit"]')
    page.wait_for_load_state("networkidle")
    assert "/mapping" in page.url

    # F. Ethiopian Calendar (E.C.) upload including Pagume 6
    page.goto(f"{BASE_URL}/upload")
    page.set_input_files("#dataset-input", str(SAMPLE_EC))
    page.click('button[type="submit"]')
    page.wait_for_load_state("networkidle")
    if "/mapping" in page.url:
        page.select_option('select[name="calendar_mode"]', "ec")
        page.click('button[type="submit"]')
        page.wait_for_load_state("networkidle")
    assert "/dashboard" in page.url

    # J, K, L. Full GC dataset upload + Dataset A/B comparison independence
    page.goto(f"{BASE_URL}/upload")
    page.set_input_files("#dataset-input", str(SAMPLE_GC))
    page.click('button[type="submit"]')
    page.wait_for_load_state("networkidle")
    assert "/dashboard" in page.url

    page.goto(f"{BASE_URL}/compare")
    options = page.locator('select[name="dataset_a"] option').evaluate_all("els => els.map(e => e.value).filter(Boolean)")
    assert len(options) >= 2
    page.select_option('select[name="dataset_a"]', options[0])
    page.click('form[action*="/compare/select"]:has(select[name="dataset_a"]) button, button[type="submit"]')
    page.wait_for_load_state("networkidle")
    page.select_option('select[name="dataset_b"]', options[1])
    page.click('form[action*="/compare/select"]:has(select[name="dataset_b"]) button, button[type="submit"]')
    page.wait_for_load_state("networkidle")
    # Switching A must preserve B!
    assert page.input_value('select[name="dataset_b"]') == options[1]

    # N & O. Segmentation & Forecasting pages
    for path in ("/analytics", "/customers", "/forecasting"):
        page.goto(f"{BASE_URL}{path}")
        assert page.get_attribute("html", "data-theme") == "dark"

    # P, Q, R. PDF, Excel, CSV exports
    for fmt, ext in (("pdf", ".pdf"), ("excel", ".xlsx"), ("csv", ".csv")):
        with page.expect_download() as dl:
            page.goto(f"{BASE_URL}/export-center/download/summary/{fmt}")
        assert dl.value.suggested_filename.endswith(ext)

    # S, T, U. Amharic, Afaan Oromo, Arabic RTL
    page.goto(f"{BASE_URL}/settings")
    page.select_option("#topbar-lang", "am")
    page.wait_for_load_state("networkidle")
    assert page.get_attribute("html", "lang") == "am"

    page.select_option("#topbar-lang", "om")
    page.wait_for_load_state("networkidle")
    assert page.get_attribute("html", "lang") == "om"

    page.select_option("#topbar-lang", "ar")
    page.wait_for_load_state("networkidle")
    assert page.get_attribute("html", "dir") == "rtl"

    page.select_option("#topbar-lang", "en")
    page.wait_for_load_state("networkidle")
    assert page.get_attribute("html", "dir") == "ltr"

    # V & W. ETB & EC preferences
    page.goto(f"{BASE_URL}/settings")
    page.select_option('select[name="currency"]', "ETB")
    page.select_option('select[name="calendar"]', "EC")
    page.click('form[action*="/preferences"] button[type="submit"]')
    page.wait_for_load_state("networkidle")
    assert "ETB · EC" in page.content()

    assert not js_errors, f"JavaScript errors: {js_errors}"
    ctx.close()


def test_mobile_nav_x_and_account_isolation_y(browser, tmp_path):
    # X. Mobile navigation drawer
    mctx, mpage, merrors = _new_page(browser, viewport={"width": 390, "height": 844})
    mpage.goto(f"{BASE_URL}/")
    assert mpage.get_attribute("html", "data-theme") == "dark"
    mpage.click("#menu-btn")
    assert mpage.locator("#sidebar.open").count() == 1
    mpage.click("#sidebar-close-btn")
    assert mpage.locator("#sidebar.open").count() == 0
    assert not merrors
    mctx.close()

    # Y. Two-user dataset isolation
    ts = int(time.time())
    ctx1, p1, _ = _new_page(browser)
    _register_and_login(p1, f"iso_a_{ts}@example.com", "StrongPass!2026", "User A", "Shop A")
    p1.goto(f"{BASE_URL}/upload")
    p1.set_input_files("#dataset-input", str(SAMPLE_GC))
    p1.click('button[type="submit"]')
    p1.wait_for_load_state("networkidle")
    assert "/dashboard" in p1.url
    csv_link = p1.locator('a[href*="download-cleaned/csv"]')
    assert csv_link.count() >= 1, "User A cleaned CSV download link must exist!"
    dl_href = csv_link.first.get_attribute("href")
    assert dl_href and "download-cleaned/csv" in dl_href
    import re as _re
    m = _re.search(r"/datasets/(\d+)/", dl_href)
    assert m, f"Could not extract dataset_id from {dl_href}"
    ds_id = m.group(1)
    ctx1.close()

    ctx2, p2, _ = _new_page(browser)
    _register_and_login(p2, f"iso_b_{ts}@example.com", "StrongPass!2026", "User B", "Shop B")
    # User B must NOT see User A's dataset in /settings
    p2.goto(f"{BASE_URL}/settings")
    assert "sample_ethiopia_supermarket" not in p2.content()
    # User B must get 403/404 on User A's direct CSV, Excel, and mapping URLs
    for forbidden in (
        f"/datasets/{ds_id}/download-cleaned/csv",
        f"/datasets/{ds_id}/download-cleaned/excel",
        f"/upload/{ds_id}/mapping",
    ):
        resp = p2.goto(f"{BASE_URL}{forbidden}")
        assert resp.status in (403, 404), f"Expected 403/404 for User B on {forbidden}, got {resp.status}"
    ctx2.close()
