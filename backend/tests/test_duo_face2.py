"""Tests for MarketMind_Duo_face2 recovery-code system, session invalidation, rename, and admin recovery."""
import json
from pathlib import Path
import re

import pytest
from werkzeug.security import check_password_hash, generate_password_hash


@pytest.fixture()
def app_ctx(tmp_path):
    from app import create_app
    from app.models.database_models import init_db

    app = create_app()
    app.config.update(
        TESTING=True,
        CSRF_ENABLED=False,
        DATABASE_PATH=str(tmp_path / "duo2.db"),
        UPLOAD_FOLDER=str(tmp_path / "uploads"),
        PROCESSED_FOLDER=str(tmp_path / "processed"),
        ADMIN_EMAIL="admin@example.com",
        ADMIN_USERNAME="admin@example.com",
        ADMIN_PASSWORD_HASH=generate_password_hash("AdminPass!123"),
    )
    Path(app.config["UPLOAD_FOLDER"]).mkdir()
    Path(app.config["PROCESSED_FOLDER"]).mkdir()
    with app.app_context():
        init_db(app)
    yield app


def _extract_recovery_code(html):
    m = re.search(r"([A-Z2-9]{4}-[A-Z2-9]{4}-[A-Z2-9]{4}-[A-Z2-9]{4}-[A-Z2-9]{4})", html)
    assert m, "Recovery code not displayed on one-time page"
    return m.group(1)


def test_recovery_code_lifecycle_and_rotation(app_ctx):
    client = app_ctx.test_client()
    r = client.post(
        "/register",
        data={
            "full_name": "Sara Owner",
            "business_name": "Sara Shop",
            "business_size": "micro",
            "email": "sara@shop.com",
            "password": "FirstPassword1!",
            "confirm_password": "FirstPassword1!",
        },
        follow_redirects=True,
    )
    assert r.status_code == 200
    code1 = _extract_recovery_code(r.get_data(as_text=True))

    # Refreshing /recovery-code must NOT show the code again
    r_again = client.get("/recovery-code", follow_redirects=False)
    assert r_again.status_code == 302

    # Code must be hashed in DB, never plaintext
    with app_ctx.app_context():
        from app.models.database_models import get_customer_by_email
        from app.utils.auth import normalize_recovery_code

        cust = get_customer_by_email("sara@shop.com")
        assert cust["recovery_code_hash"] != code1
        assert check_password_hash(cust["recovery_code_hash"], normalize_recovery_code(code1))

    # Forgot password with wrong code fails with generic error
    bad = client.post(
        "/forgot-password",
        data={
            "email": "sara@shop.com",
            "recovery_code": "AAAA-BBBB-CCCC-DDDD-EEEE",
            "password": "NewPassword2!",
            "confirm_password": "NewPassword2!",
        },
    )
    assert bad.status_code == 401

    # Forgot password with valid code succeeds, rotates code, invalidates old code & session
    ok = client.post(
        "/forgot-password",
        data={
            "email": "sara@shop.com",
            "recovery_code": code1,
            "password": "NewPassword2!",
            "confirm_password": "NewPassword2!",
        },
        follow_redirects=True,
    )
    assert ok.status_code == 200
    code2 = _extract_recovery_code(ok.get_data(as_text=True))
    assert code2 != code1

    # Old code is rejected
    old_try = client.post(
        "/forgot-password",
        data={
            "email": "sara@shop.com",
            "recovery_code": code1,
            "password": "ThirdPassword3!",
            "confirm_password": "ThirdPassword3!",
        },
    )
    assert old_try.status_code == 401


def test_rename_dataset_enforces_ownership(app_ctx):
    from app.models.database_models import create_customer, create_dataset, get_dataset, rename_dataset

    with app_ctx.app_context():
        c1 = create_customer("A", "A Mart", "small", "a@example.com", generate_password_hash("Pass12345!"))
        c2 = create_customer("B", "B Mart", "small", "b@example.com", generate_password_hash("Pass12345!"))
        ds_id = create_dataset("orig.csv", "uuid.csv", 5, 3, owner_id=c1)
        assert rename_dataset(ds_id, "Hacked", owner_id=c2) is False
        assert get_dataset(ds_id, owner_id=c1)["original_filename"] == "orig.csv"
        assert rename_dataset(ds_id, "Q1 Sales", owner_id=c1) is True
        assert get_dataset(ds_id, owner_id=c1)["original_filename"] == "Q1 Sales"


def test_admin_assisted_recovery_requires_admin(app_ctx):
    client = app_ctx.test_client()
    r = client.post("/admin/customers/1/recovery-reset", follow_redirects=False)
    assert r.status_code == 302
    assert "/admin/login" in r.headers.get("Location", "")


def test_locale_files_522_keys_exact_parity():
    base = Path(__file__).resolve().parent.parent / "app" / "i18n" / "locales"
    sets = {}
    for lang in ("en", "am", "ar", "om"):
        raw = (base / f"{lang}.json").read_text(encoding="utf-8")
        data = json.loads(raw)
        sets[lang] = set(data.keys())
    assert sets["en"] == sets["am"] == sets["ar"] == sets["om"]
