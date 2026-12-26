"""Tests for Customer / Administrator separation, Admin auth, Sample-data isolation, and permanent branding."""
import io
import time

import pytest
from werkzeug.security import generate_password_hash

from app import create_app


@pytest.fixture()
def admin_client(tmp_path):
    app = create_app({
        "TESTING": True,
        "CSRF_ENABLED": False,
        "DATABASE_PATH": tmp_path / "test.db",
        "UPLOAD_FOLDER": tmp_path / "uploads",
        "PROCESSED_FOLDER": tmp_path / "processed",
        "ADMIN_USERNAME": "yh_admin",
        "ADMIN_PASSWORD_HASH": generate_password_hash("StrongDemoPass#2026"),
        "ADMIN_SESSION_TIMEOUT_MINUTES": 30,
        "ADMIN_MAX_LOGIN_ATTEMPTS": 3,
        "ADMIN_LOCKOUT_SECONDS": 300,
    })
    return app.test_client()


def test_customer_home_has_no_sample_button_or_login_wall(admin_client):
    resp = admin_client.get("/")
    assert resp.status_code == 200
    assert b"/upload/sample" not in resp.data
    assert b"Load Sample" not in resp.data
    assert b"password" not in resp.data.lower()


def test_public_sample_upload_and_branding_routes_removed(admin_client):
    assert admin_client.post("/upload/sample").status_code == 404
    assert admin_client.get("/branding").status_code == 404


def test_unauthorized_admin_endpoints_blocked(admin_client):
    for path in ("/admin", "/admin/", "/admin/logs"):
        r = admin_client.get(path, follow_redirects=False)
        assert r.status_code == 302
        assert "/admin/login" in r.headers.get("Location", "")
    assert admin_client.get("/admin/diagnostics").status_code == 401
    for path in ("/admin/sample/load", "/admin/sample/reset"):
        r = admin_client.post(path, follow_redirects=False)
        assert r.status_code == 302
        assert "/admin/login" in r.headers.get("Location", "")


def test_admin_unconfigured_refuses_login(tmp_path):
    app = create_app({
        "TESTING": True,
        "CSRF_ENABLED": False,
        "DATABASE_PATH": tmp_path / "unconf.db",
        "UPLOAD_FOLDER": tmp_path / "uploads",
        "PROCESSED_FOLDER": tmp_path / "processed",
        "ADMIN_USERNAME": "",
        "ADMIN_PASSWORD_HASH": "",
    })
    c = app.test_client()
    r = c.post("/admin/login", data={"username": "admin", "password": "secret"})
    assert r.status_code == 503


def test_admin_auth_rate_limiting_and_session_expiry(admin_client):
    # Wrong password attempts trigger rate limiting (max 3)
    assert admin_client.post("/admin/login", data={"username": "yh_admin", "password": "wrong"}).status_code == 401
    assert admin_client.post("/admin/login", data={"username": "yh_admin", "password": "wrong"}).status_code == 401
    assert admin_client.post("/admin/login", data={"username": "yh_admin", "password": "wrong"}).status_code == 401
    assert admin_client.post("/admin/login", data={"username": "yh_admin", "password": "wrong"}).status_code == 429


def test_admin_sample_load_reuse_and_reset_preserves_customer_data(tmp_path):
    app = create_app({
        "TESTING": True,
        "CSRF_ENABLED": False,
        "DATABASE_PATH": tmp_path / "sep.db",
        "UPLOAD_FOLDER": tmp_path / "uploads",
        "PROCESSED_FOLDER": tmp_path / "processed",
        "ADMIN_USERNAME": "sep_admin",
        "ADMIN_PASSWORD_HASH": generate_password_hash("StrongDemoPass#2026"),
    })
    c = app.test_client()

    # Customer uploads a real dataset
    sales_csv = (
        b"Transaction ID,Product Name,Quantity,Unit Price,Transaction Date,Total Amount\n"
        b"T1,Coffee,2,100,2025-01-01,200\n"
    )
    r = c.post("/upload", data={"dataset": (io.BytesIO(sales_csv), "real.csv")}, content_type="multipart/form-data", follow_redirects=False)
    c.post(r.headers["Location"], data={
        "map_transaction_id": "Transaction ID",
        "map_product": "Product Name",
        "map_quantity": "Quantity",
        "map_unit_price": "Unit Price",
        "map_date": "Transaction Date",
        "map_total_amount": "Total Amount",
    })

    # Admin signs in
    login = c.post("/admin/login", data={"username": "sep_admin", "password": "StrongDemoPass#2026"}, follow_redirects=False)
    assert login.status_code == 302

    # Admin loads sample twice -> reused, no duplicate
    c.post("/admin/sample/load")
    c.post("/admin/sample/load")
    diag = c.get("/admin/diagnostics").get_json()
    assert diag["datasets_sample"] == 1
    assert diag["datasets_customer"] == 1

    # Admin resets sample -> customer dataset untouched
    c.post("/admin/sample/reset")
    diag2 = c.get("/admin/diagnostics").get_json()
    assert diag2["datasets_sample"] == 0
    assert diag2["datasets_customer"] == 1

    # Expire session manually -> redirected to login
    with c.session_transaction() as sess:
        sess["admin_login_at"] = time.time() - 3600
    assert c.get("/admin", follow_redirects=False).status_code == 302
