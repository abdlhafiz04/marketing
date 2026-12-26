"""Tests for DuoFace 8 web upload, auto-processing, manual confirmation, validation, security and DB.

Reflects intended DuoFace 8 behaviour:
- Unambiguous structured uploads (CSV, XLSX, XLS, TXT, JSON) auto-map, clean, save,
  activate, and redirect directly to /dashboard.
- Ambiguous columns, ambiguous EC/GC dates, mixed currencies, and PDF/OCR uploads
  redirect to /upload/<id>/mapping for human confirmation.
- Unsupported file extensions (e.g. .exe, .docx) are rejected cleanly.
"""
import io
import json
import os
import re

import pandas as pd

from app import create_app
from app.models import database_models
from app.services.data_loader import guess_column_mapping

HEADER = "Transaction ID,Customer ID,Product Name,Category,Quantity,Unit Price,Transaction Date,Total Amount\n"
CSV_BYTES = (HEADER + "T1,C1,Milk,Dairy,2,10,2026-01-01,20\nT2,C2,Bread,Bakery,1,5,2026-01-02,5\n").encode()
AMBIG_BYTES = b"col_a,col_b\n2014-05-01,100\n2014-05-02,200\n"
AMBIG_DATE_BYTES = b"date,product,total_amount\n2014-05-01,Teff,500\n2014-05-02,Sugar,240\n"


def upload(client, content, filename):
    return client.post("/upload", data={"dataset": (io.BytesIO(content), filename)}, content_type="multipart/form-data")


def mapping_form():
    columns = HEADER.strip().split(",")
    return {f"map_{field}": column for field, column in guess_column_mapping(columns).items()}


def test_homepage_loads(client):
    response = client.get("/")
    assert response.status_code == 200
    assert b"MarketMind" in response.data


def test_pages_redirect_to_upload_when_no_dataset(client):
    for url in ["/dashboard", "/analytics", "/customers", "/forecasting", "/insights", "/overview"]:
        response = client.get(url)
        assert response.status_code == 302, url
        assert "/upload" in response.headers["Location"]


def test_unknown_page_shows_friendly_404(client):
    response = client.get("/does-not-exist")
    assert response.status_code == 404
    assert b"Traceback" not in response.data


def test_clean_csv_auto_processes_to_dashboard(client):
    response = upload(client, CSV_BYTES, "sales.csv")
    assert response.status_code == 302
    assert "/dashboard" in response.headers["Location"]
    page = client.get("/dashboard")
    assert page.status_code == 200
    assert b"YOUR FILE IS READY" in page.data


def test_clean_xlsx_auto_processes_to_dashboard(client):
    buffer = io.BytesIO()
    pd.read_csv(io.BytesIO(CSV_BYTES)).to_excel(buffer, index=False)
    response = upload(client, buffer.getvalue(), "sales.xlsx")
    assert response.status_code == 302
    assert "/dashboard" in response.headers["Location"]


def test_clean_txt_and_json_auto_process_to_dashboard(client):
    df = pd.read_csv(io.BytesIO(CSV_BYTES))
    txt_bytes = df.to_csv(index=False, sep="\t").encode("utf-8")
    res_txt = upload(client, txt_bytes, "sales.txt")
    assert res_txt.status_code == 302 and "/dashboard" in res_txt.headers["Location"]

    json_bytes = json.dumps(df.to_dict(orient="records")).encode("utf-8")
    res_json = upload(client, json_bytes, "sales.json")
    assert res_json.status_code == 302 and "/dashboard" in res_json.headers["Location"]


def test_ambiguous_columns_require_manual_mapping(client):
    response = upload(client, AMBIG_BYTES, "ambig.csv")
    assert response.status_code == 302 and "/mapping" in response.headers["Location"]
    page = client.get(response.headers["Location"])
    assert page.status_code == 200 and b"Which column is which" in page.data


def test_ambiguous_ec_gc_dates_require_manual_confirmation(client):
    response = upload(client, AMBIG_DATE_BYTES, "years_2014.csv")
    assert response.status_code == 302 and "/mapping" in response.headers["Location"]


def test_unsupported_extension_is_rejected(client):
    response = upload(client, b"hello", "malware.exe")
    assert response.status_code == 302
    page = client.get(response.headers["Location"])
    assert b"Supported file types" in page.data


def test_fake_excel_file_is_rejected(client):
    response = upload(client, b"this is not a zip file", "fake.xlsx")
    assert b"not a real Excel" in client.get(response.headers["Location"]).data


def test_binary_file_named_csv_is_rejected(client):
    response = upload(client, bytes(range(256)) * 20, "binary.csv")
    assert b"does not look like a readable text CSV" in client.get(response.headers["Location"]).data


def test_file_that_is_too_big_is_rejected(app, client):
    app.config["MAX_CONTENT_LENGTH"] = 200
    response = upload(client, CSV_BYTES * 20, "big.csv")
    assert response.status_code == 413
    assert b"too large" in response.data.lower()


def test_mapping_without_date_shows_error(client):
    location = upload(client, AMBIG_BYTES, "ambig.csv").headers["Location"]
    form = mapping_form()
    form["map_date"] = ""
    response = client.post(location, data=form)
    assert b"Transaction Date" in response.data and response.status_code == 200


def test_user_file_name_is_never_used_as_a_path(app, client):
    upload(client, CSV_BYTES, "../../evil.csv")
    stored = os.listdir(app.config["UPLOAD_FOLDER"])
    assert len(stored) == 1 and "evil" not in stored[0] and stored[0].endswith(".csv")


def test_database_operations(app):
    with app.app_context():
        dataset_id = database_models.create_dataset("a.csv", "x.csv", 10, 3)
        assert database_models.get_dataset(dataset_id)["status"] == "uploaded"
        assert database_models.set_active(dataset_id) is False
        database_models.mark_processed(dataset_id, "p.csv", {"date": "d"}, {"rows_final": 9})
        active = database_models.get_active_dataset()
        assert active["id"] == dataset_id and active["row_count"] == 9
        assert database_models.delete_dataset(dataset_id)["id"] == dataset_id
        assert database_models.get_active_dataset() is None


def test_sql_injection_text_is_stored_as_plain_text(app):
    with app.app_context():
        database_models.create_dataset("x'; DROP TABLE datasets; --", "y.csv", 1, 2)
        assert len(database_models.list_datasets()) == 1


def test_csrf_token_is_required_for_posts(tmp_path):
    secure_app = create_app({
        "TESTING": True, "CSRF_ENABLED": True, "UPLOAD_FOLDER": tmp_path / "u",
        "PROCESSED_FOLDER": tmp_path / "p", "DATABASE_PATH": tmp_path / "t.db",
    })
    client = secure_app.test_client()
    assert client.post("/upload", data={"dataset": (io.BytesIO(CSV_BYTES), "a.csv")}).status_code == 400
    assert re.search(r"csrf_token", client.get("/").data.decode("utf-8", errors="ignore")) is not None
