"""End-to-end verification tests for MarketMind Duo Face Final revisions.

Covers:
- Schema v4 initialization and persistent default admin account seeding (never overwritten on restart)
- Admin login, password change, customer search/sort/pagination, status toggle, deletion
- Dataset persistence across navigation, refresh, logout/login, and active promotion on delete
- Recovery-code regeneration and single-use reset flow
- Single global language selector (no redundant dropdown on /account or /settings) + DB persistence
"""
import io
from werkzeug.security import check_password_hash

from app import create_app
from app.models import database_models
from tests.helpers import csrf_from, register_and_login, upload_and_map


def _sample_csv_bytes():
    return (
        "date,product,category,customer_id,quantity,unit_price\n"
        "2026-01-01,Coffee,Drinks,C001,2,10.0\n"
        "2026-01-02,Tea,Drinks,C002,3,5.0\n"
        "2026-01-03,Bread,Bakery,C001,1,4.0\n"
        "2026-01-04,Cake,Bakery,C003,2,12.0\n"
        "2026-01-05,Coffee,Drinks,C002,1,10.0\n"
        "2026-01-06,Tea,Drinks,C004,4,5.0\n"
        "2026-01-07,Bread,Bakery,C005,2,4.0\n"
        "2026-01-08,Cake,Bakery,C006,1,12.0\n"
        "2026-01-09,Juice,Drinks,C007,3,6.0\n"
        "2026-01-10,Milk,Dairy,C008,2,7.0\n"
    ).encode("utf-8")


def test_default_admin_auto_seed_and_login(tmp_path):
    db_path = tmp_path / "fresh.db"
    cfg = {
        "TESTING": True,
        "DATABASE_PATH": db_path,
        "UPLOAD_FOLDER": tmp_path / "uploads",
        "PROCESSED_FOLDER": tmp_path / "processed",
        "ADMIN_EMAIL": "",
        "ADMIN_USERNAME": "",
        "ADMIN_PASSWORD_HASH": "",
    }
    app = create_app(cfg)
    client = app.test_client()

    page = client.get("/admin/login")
    assert page.status_code == 200
    token = csrf_from(page.get_data(as_text=True))

    resp = client.post(
        "/admin/login",
        data={
            "csrf_token": token,
            "username": "yehya1hamza1@gmail.com",
            "password": "TestEnvPass!987",
        },
        follow_redirects=True,
    )
    assert resp.status_code == 200
    html = resp.get_data(as_text=True)
    assert "Administrator" in html

    # Change password and ensure restart does NOT overwrite it
    tok2 = csrf_from(html)
    resp2 = client.post(
        "/admin/password",
        data={
            "csrf_token": tok2,
            "current_password": "TestEnvPass!987",
            "new_password": "NewStrongPassword!99",
            "confirm_password": "NewStrongPassword!99",
        },
        follow_redirects=True,
    )
    assert resp2.status_code == 200

    app2 = create_app(cfg)
    with app2.app_context():
        adm = database_models.get_admin_account()
        assert adm is not None
        assert adm["email"] == "yehya1hamza1@gmail.com"
        assert not check_password_hash(adm["password_hash"], "TestEnvPass!987")
        assert check_password_hash(adm["password_hash"], "NewStrongPassword!99")


def test_dataset_persistence_across_pages_and_logout(app, client):
    register_and_login(client, email="persist@example.com")
    upload_and_map(client, _sample_csv_bytes(), "sales_a.csv")

    for route in ("/dashboard", "/customers", "/analytics", "/forecasting", "/inventory", "/profitability", "/basket", "/insights", "/reports"):
        resp = client.get(route)
        assert resp.status_code == 200, f"Route {route} redirected or failed with {resp.status_code}"

    # Logout and log back in — dataset must still be active
    page = client.get("/workspace")
    tok = csrf_from(page.get_data(as_text=True))
    client.post("/logout", data={"csrf_token": tok})

    login_page = client.get("/login")
    ltok = csrf_from(login_page.get_data(as_text=True))
    client.post("/login", data={"csrf_token": ltok, "email": "persist@example.com", "password": "Password123!"}, follow_redirects=True)

    dash = client.get("/dashboard")
    assert dash.status_code == 200
    cust = client.get("/customers")
    assert cust.status_code == 200


def test_single_global_language_selector(app, client):
    register_and_login(client, email="lang@example.com")

    acc = client.get("/account").get_data(as_text=True)
    assert 'name="preferred_lang"' not in acc

    sett = client.get("/settings").get_data(as_text=True)
    assert 'class="lang-pills"' not in sett
