"""MarketMind DuoFace 18 real Tesseract OCR & image preprocessing tests."""
from pathlib import Path
import os
import tempfile
from unittest import mock

from PIL import Image, ImageDraw, ImageFont, ImageFilter

from app.services import file_converter as fc
from app.utils.errors import DataError


def _make_receipt_image(width=900, height=420, low_quality=False):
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
    if font is None:
        font = ImageFont.load_default()
    lines = [
        "DATE: 2026-12-20",
        "Product        Qty   Price   Total",
        "Teff White      2    150.00  300.00",
        "Sugar           3    110.00  330.00",
        "Cooking Oil     1    240.00  240.00",
    ]
    y = 35
    for ln in lines:
        draw.text((40, y), ln, fill=(15, 15, 15), font=font)
        y += 65
    if low_quality:
        img = img.resize((width // 2, height // 2), Image.Resampling.BILINEAR)
        img = img.filter(ImageFilter.GaussianBlur(radius=0.6))
    return img


def test_tesseract_status_reports_real_availability():
    status = fc.get_tesseract_status()
    assert status["pytesseract_installed"] is True
    assert status["available"] is True
    assert status["executable"] is not None
    assert "eng" in status["languages"]
    assert "tesseract" in (status["version"] or "").lower()
    assert status["install_url"].startswith("https://")


def test_real_ocr_png_jpg_webp_and_original_preserved():
    with tempfile.TemporaryDirectory() as td:
        base_img = _make_receipt_image()
        for ext, fmt in (("png", "PNG"), ("jpg", "JPEG"), ("webp", "WEBP")):
            p = Path(td) / f"receipt.{ext}"
            base_img.save(p, format=fmt)
            before = p.read_bytes()
            df, meta = fc.read_image_ocr(p)
            assert p.read_bytes() == before, f"Original {ext} image was mutated!"
            assert meta["extraction_method"] == "tesseract_ocr"
            assert meta["ocr_language"] == "eng"
            assert len(df) >= 2, f"Expected >=2 parsed rows from {ext}, got {len(df)}"
            assert "Teff" in meta["raw_text_preview"] or "Sugar" in meta["raw_text_preview"]


def test_low_quality_image_preprocessing_succeeds():
    with tempfile.TemporaryDirectory() as td:
        p = Path(td) / "low_q.png"
        _make_receipt_image(low_quality=True).save(p, format="PNG")
        df, meta = fc.read_image_ocr(p)
        assert len(df) >= 1
        assert "Sugar" in meta["raw_text_preview"] or "Teff" in meta["raw_text_preview"]


def test_exif_rotated_image_transposed():
    img = _make_receipt_image(width=600, height=300)
    exif = img.getexif()
    exif[274] = 6  # Orientation: Rotate 90 CW (needs transpose)
    with tempfile.TemporaryDirectory() as td:
        p = Path(td) / "rotated.jpg"
        img.save(p, format="JPEG", exif=exif.tobytes())
        with Image.open(p) as opened:
            processed = fc.preprocess_image_for_ocr(opened)
            assert processed.mode == "L"
            # Transposed dimensions swap aspect ratio (height > width after 90° rotation)
            assert processed.size[1] > processed.size[0]


def test_corrupted_image_raises_clear_error():
    with tempfile.TemporaryDirectory() as td:
        p = Path(td) / "broken.png"
        p.write_bytes(b"not a valid png image payload")
        try:
            fc.read_image_ocr(p)
            raise AssertionError("Expected DataError for corrupted image")
        except DataError as exc:
            assert "corrupted" in str(exc).lower() or "unreadable" in str(exc).lower()


def test_missing_tesseract_executable_raises_helpful_windows_message():
    with tempfile.TemporaryDirectory() as td:
        p = Path(td) / "sample.png"
        _make_receipt_image().save(p, format="PNG")
        with mock.patch.object(fc, "find_tesseract_executable", return_value=(None, None)):
            try:
                fc.read_image_ocr(p)
                raise AssertionError("Expected DataError when Tesseract is missing")
            except DataError as exc:
                msg = str(exc)
                assert "Tesseract OCR engine is not installed" in msg
                assert "TESSERACT_CMD" in msg
                assert "https://" in msg


def test_missing_language_pack_raises_clear_message():
    with tempfile.TemporaryDirectory() as td:
        p = Path(td) / "sample.png"
        _make_receipt_image().save(p, format="PNG")
        status = fc.get_tesseract_status()
        if "amh" not in status["languages"]:
            try:
                fc.read_image_ocr(p, lang="amh")
                raise AssertionError("Expected DataError for missing 'amh' language pack")
            except DataError as exc:
                assert "amh" in str(exc).lower()
                assert "not installed" in str(exc).lower()
        if "ara" not in status["languages"]:
            try:
                fc.read_image_ocr(p, lang="ara")
                raise AssertionError("Expected DataError for missing 'ara' language pack")
            except DataError as exc:
                assert "ara" in str(exc).lower()
                assert "not installed" in str(exc).lower()
