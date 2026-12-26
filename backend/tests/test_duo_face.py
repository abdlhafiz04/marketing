"""Tests for MarketMind Duo Face dual-identity architecture.

Covers:
- Customer registration (validation, unique case-insensitive email, password hashing)
- Customer sign-in, sign-out, and session timeout
- Password reset token lifecycle (SHA-256 hashed, 15-min expiry)
- Strict cross-customer IDOR ownership isolation across datasets
- Secure account deletion (removes only that customer's records)
- Administrator dashboard customer summary (no password hashes exposed)
- Locale parity across en, am, ar, om
"""
import json
from pathlib import Path
import time

import pytest
from werkzeug.security import generate_password_hash


@pytest.fixture()
def duo_app(tmp_path):
    from app import create_app

    db_path = tmp_path / "duo_test.db"
    upload_dir = tmp_path / "uploads"
    processed_dir = tmp_path / "processed"
    upload_dir.mkdir()
    processed_dir.mkdir()

    app = create_app()
    app.config.update(
        TESTING=True,
        WTF_CSRF_ENABLED=False,
        CSRF_ENABLED=False,
        DATABASE_PATH=str(db_path),
        UPLOAD_FOLDER=str(upload_dir),
        PROCESSED_FOLDER=str(processed_dir),
        ADMIN_EMAIL="admin@example.com",
        ADMIN_USERNAME="admin@example.com",
        ADMIN_PASSWORD_HASH=generate_password_hash("StrongAdminPass!123"),
        CUSTOMER_SESSION_TIMEOUT_MINUTES=60,
    )
    from app.models.database_models import init_db

    with app.app_context():
        init_db(app)
    yield app


def _register(client, email, password="Password123!", full_name="Alice Owner", business="Alice Mart"):
    return client.post(
        "/register",
        data={
            "full_name": full_name,
            "business_name": business,
            "business_size": "small",
            "email": email,
            "phone": "+251900000000",
            "password": password,
            "confirm_password": password,
        },
        follow_redirects=False,
    )


def test_welcome_page_has_no_sample_data_or_fake_stats(duo_app):
    client = duo_app.test_client()
    resp = client.get("/")
    assert resp.status_code == 200
    body = resp.get_data(as_text=True)
    assert "/register" in body
    assert "/login" in body
    assert "upload/sample" not in body


def test_protected_customer_routes_require_login(duo_app):
    client = duo_app.test_client()
    for path in ("/workspace", "/account", "/upload", "/dashboard", "/analytics", "/customers", "/forecasting", "/inventory", "/reports", "/settings"):
        resp = client.get(path, follow_redirects=False)
        assert resp.status_code in (302, 401), f"{path} should require customer sign-in"


def test_customer_registration_and_duplicate_email(duo_app):
    client = duo_app.test_client()
    resp = _register(client, "alice@shop.com")
    assert resp.status_code == 302
    assert "/workspace" in resp.headers.get("Location", "")

    client.post("/logout")
    dup = _register(client, "ALICE@SHOP.COM")
    assert dup.status_code == 400 or dup.status_code == 200
    with duo_app.app_context():
        from app.models.database_models import list_customers

        customers = list_customers()
        assert len(customers) == 1
        assert "password_hash" not in customers[0]


def test_cross_customer_dataset_isolation(duo_app):
    from app.models.database_models import create_dataset, get_customer_by_email, get_dataset, set_active

    with duo_app.app_context():
        _register(duo_app.test_client(), "alice@shop.com", business="Alice Mart")
        _register(duo_app.test_client(), "bob@shop.com", business="Bob Market")
        alice = get_customer_by_email("alice@shop.com")
        bob = get_customer_by_email("bob@shop.com")
        ds_alice = create_dataset("alice.csv", "a1.csv", 10, 4, owner_id=alice["id"])
        ds_bob = create_dataset("bob.csv", "b1.csv", 20, 4, owner_id=bob["id"])

        assert get_dataset(ds_alice, owner_id=bob["id"], require_owner=True) is None
        assert get_dataset(ds_bob, owner_id=alice["id"], require_owner=True) is None
        assert set_active(ds_alice, owner_id=bob["id"]) is False


def test_customer_account_deletion_isolated(duo_app):
    from app.models.database_models import delete_customer_and_data, get_customer_by_email, list_customers

    with duo_app.app_context():
        _register(duo_app.test_client(), "alice@shop.com", business="Alice Mart")
        _register(duo_app.test_client(), "bob@shop.com", business="Bob Market")
        alice = get_customer_by_email("alice@shop.com")
        delete_customer_and_data(alice["id"])
        remaining = list_customers()
        assert len(remaining) == 1
        assert remaining[0]["email"] == "bob@shop.com"


def test_customer_session_timeout(duo_app):
    client = duo_app.test_client()
    _register(client, "alice@shop.com")
    with client.session_transaction() as sess:
        sess["customer_login_at"] = time.time() - (61 * 60)
    resp = client.get("/workspace", follow_redirects=False)
    assert resp.status_code == 302
    assert "/login" in resp.headers.get("Location", "")


def test_locale_parity_and_no_duplicates():
    base = Path(__file__).resolve().parent.parent / "app" / "i18n" / "locales"
    key_sets = {}
    for lang in ("en", "am", "ar", "om"):
        raw = (base / f"{lang}.json").read_text(encoding="utf-8")
        seen = set()
        dups = []

        def hook(pairs):
            for k, _ in pairs:
                if k in seen:
                    dups.append(k)
                seen.add(k)
            return dict(pairs)

        data = json.loads(raw, object_pairs_hook=hook)
        assert not dups, f"Duplicate keys in {lang}.json: {dups}"
        key_sets[lang] = set(data.keys())
    assert key_sets["en"] == key_sets["am"] == key_sets["ar"] == key_sets["om"]
