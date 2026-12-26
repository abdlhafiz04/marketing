"""MarketMind DuoFace 19 final reliability, security & acceptance tests."""
from contextlib import closing
from pathlib import Path
import json
import logging
import re
import sqlite3
import tempfile
import types

from PIL import Image, ImageDraw, ImageFont

from app.services import file_converter as fc


def _make_receipt(width=900, height=400):
    img = Image.new("RGB", (width, height), (255, 255, 255))
    draw = ImageDraw.Draw(img)
    font = None
    for cand in (
        "/usr/share/fonts/truetype/dejavu/DejaVuSansMono.ttf",
        "/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf",
    ):
        if Path(cand).exists():
            font = ImageFont.truetype(cand, 26)
            break
    font = font or ImageFont.load_default()
    lines = [
        "DATE: 2026-12-23",
        "Product        Qty   Price   Total",
        "Teff White      2    150.00  300.00",
        "Sugar           3    110.00  330.00",
    ]
    y = 40
    for ln in lines:
        draw.text((40, y), ln, fill=(10, 10, 10), font=font)
        y += 70
    return img


def test_no_hardcoded_secrets_or_old_passwords_in_repo():
    forbidden = [
        bytes.fromhex("6d61726b65745f70726f263131").decode("utf-8"),
        r"AIza[0-9A-Za-z\-_]{35}",
        r"BEGIN (RSA|EC|OPENSSH) PRIVATE KEY",
    ]
    for p in Path(".").rglob("*"):
        if not p.is_file() or any(part in {"__pycache__", ".git", ".venv", ".pytest_cache"} for part in p.parts):
            continue
        if p.suffix.lower() not in {".py", ".html", ".js", ".css", ".md", ".json"}:
            continue
        if p.name == "test_duoface19_acceptance.py":
            continue
        txt = p.read_text(encoding="utf-8", errors="ignore")
        for pat in forbidden:
            assert not re.search(pat, txt), f"Forbidden credential/secret pattern found in {p}"


def test_all_six_image_formats_ocr_and_require_human_verification():
    formats = [
        ("png", "PNG"),
        ("jpg", "JPEG"),
        ("jpeg", "JPEG"),
        ("webp", "WEBP"),
        ("bmp", "BMP"),
        ("tiff", "TIFF"),
    ]
    base_img = _make_receipt()
    with tempfile.TemporaryDirectory() as td:
        for ext, pil_fmt in formats:
            p = Path(td) / f"receipt.{ext}"
            base_img.save(p, format=pil_fmt)
            orig_bytes = p.read_bytes()
            df, meta = fc.read_any_dataset_file(p, ext)
            assert p.read_bytes() == orig_bytes, f"Original {ext} file modified!"
            assert meta["requires_verification"] is True, f"{ext} OCR must always require verification"
            assert meta["extraction_method"] == "tesseract_ocr"
            assert len(df) >= 2, f"Expected >=2 rows from {ext}, got {len(df)}"


def test_shared_admin_bootstrap_without_random_password_file():
    from config import Config
    from app.models.database_models import SCHEMA, _seed_default_admin

    with tempfile.TemporaryDirectory() as td:
        dbp = Path(td) / "shared_admin.db"
        app = types.SimpleNamespace(
            config={
                "DATABASE_PATH": dbp,
                "DEFAULT_ADMIN_EMAIL": Config.DEFAULT_ADMIN_EMAIL,
                "DEFAULT_ADMIN_PASSWORD_HASH": Config.DEFAULT_ADMIN_PASSWORD_HASH,
                "ADMIN_EMAIL": "",
                "ADMIN_USERNAME": "",
                "ADMIN_PASSWORD": "",
                "ADMIN_PASSWORD_HASH": "",
            },
            logger=logging.getLogger("mm_test"),
        )
        with closing(sqlite3.connect(str(dbp))) as conn:
            conn.executescript(SCHEMA)
            _seed_default_admin(conn, app)
            conn.commit()
            rows = conn.execute("SELECT email, password_hash, password_changed_at FROM admin_accounts").fetchall()
            assert len(rows) == 1
            assert rows[0][0] == "yehya1hamza1@gmail.com"
            assert rows[0][1].startswith("pbkdf2:sha256:600000$")
            assert rows[0][2] is not None
        assert not (Path(td) / "ADMIN_INITIAL_ACCESS.txt").exists()


def test_all_four_locales_synchronized_and_rtl_ready():
    counts = {}
    for lang in ("en", "am", "om", "ar"):
        d = json.loads(Path(f"app/i18n/locales/{lang}.json").read_text(encoding="utf-8"))
        empty = [k for k, v in d.items() if not str(v).strip()]
        assert not empty, f"Empty values in {lang}: {empty[:5]}"
        counts[lang] = len(d)
    assert len(set(counts.values())) == 1, f"Locale mismatch: {counts}"
    assert 'dir="{{ text_dir }}"' in Path("templates/base.html").read_text(encoding="utf-8")
