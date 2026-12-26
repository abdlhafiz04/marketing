"""MarketMind One-Command Application Launcher (Windows 10/11, macOS, Linux).

Usage:
    python runall.py          Start MarketMind, verify /health, and open browser
    python runall.py --check  Run diagnostics only (no server started)
"""
import argparse
import importlib.util
import os
import re
import signal
import socket
import sys
import threading
import time
import urllib.request
import webbrowser
from pathlib import Path

ROOT_DIR = Path(__file__).resolve().parent
if str(ROOT_DIR) not in sys.path:
    sys.path.insert(0, str(ROOT_DIR))

PID_FILE = ROOT_DIR / "instance" / "marketmind.pid"

if hasattr(sys.stdout, "reconfigure"):
    try:
        sys.stdout.reconfigure(errors="replace")
    except Exception:
        pass

PACKAGE_IMPORT_MAP = {
    "flask": "flask",
    "pandas": "pandas",
    "numpy": "numpy",
    "matplotlib": "matplotlib",
    "seaborn": "seaborn",
    "scikit-learn": "sklearn",
    "openpyxl": "openpyxl",
    "xlrd": "xlrd",
    "pdfplumber": "pdfplumber",
    "pillow": "PIL",
    "Pillow": "PIL",
    "pytesseract": "pytesseract",
    "reportlab": "reportlab",
    "python-dotenv": "dotenv",
    "arabic-reshaper": "arabic_reshaper",
    "python-bidi": "bidi",
    "tzdata": "tzdata",
    "pytest": "pytest",
    "gunicorn": "gunicorn",
}

OPTIONAL_PACKAGES = {"gunicorn", "pytest"}

REQUIRED_FILES = [
    "app.py",
    "config.py",
    "requirements.txt",
    "app/__init__.py",
    "app/models/database_models.py",
    "app/services/data_loader.py",
    "app/services/data_cleaner.py",
    "data/sample_data.csv",
    "templates/base.html",
    "static/css/style.css",
]


def _write_pid():
    try:
        PID_FILE.parent.mkdir(parents=True, exist_ok=True)
        PID_FILE.write_text(str(os.getpid()), encoding="utf-8")
    except Exception:
        pass


def _remove_pid():
    try:
        PID_FILE.unlink(missing_ok=True)
    except Exception:
        pass


def check_python_version():
    if sys.version_info < (3, 10):
        print(
            f"[ERROR] Python 3.10+ required. Found "
            f"{sys.version_info.major}.{sys.version_info.minor}.{sys.version_info.micro}"
        )
        return False
    print(f"[OK] Python {sys.version_info.major}.{sys.version_info.minor}.{sys.version_info.micro}")
    return True


def check_required_files():
    missing = [rel for rel in REQUIRED_FILES if not (ROOT_DIR / rel).exists()]
    if missing:
        print("[ERROR] Missing required project files:")
        for rel in missing:
            print(f"  - {rel}")
        return False
    print(f"[OK] Project structure verified ({len(REQUIRED_FILES)} core files present).")
    return True


def parse_requirements(req_path: Path):
    packages = []
    if not req_path.exists():
        return packages
    for raw_line in req_path.read_text(encoding="utf-8-sig").splitlines():
        line = raw_line.split("#", 1)[0].strip()
        if not line:
            continue
        name = re.split(r"[<>=!~\[]", line, maxsplit=1)[0].strip().lower()
        if name:
            packages.append((name, line))
    return packages


def check_dependencies(req_path: Path):
    missing_req, missing_opt = [], []
    for pkg_name, raw_spec in parse_requirements(req_path):
        import_name = PACKAGE_IMPORT_MAP.get(pkg_name, pkg_name.replace("-", "_"))
        if importlib.util.find_spec(import_name) is None:
            (missing_opt if pkg_name in OPTIONAL_PACKAGES else missing_req).append(raw_spec)

    if missing_req:
        print("\n[ERROR] Missing required Python packages:")
        for spec in missing_req:
            print(f"  - {spec}")
        print("\nInstall them by running:")
        print(f'  "{sys.executable}" -m pip install -r requirements.txt')
        return False
    if missing_opt:
        print(f"[INFO] Optional packages not installed: {', '.join(missing_opt)}")
    print("[OK] All required dependencies are installed.")
    return True


def is_port_in_use(host: str, port: int) -> bool:
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as sock:
        sock.settimeout(0.4)
        return sock.connect_ex((host, port)) == 0


def find_available_port(host: str, start_port: int, attempts: int = 20):
    for port in range(start_port, start_port + attempts):
        if not is_port_in_use(host, port):
            return port
    return None


def wait_for_health(url: str, timeout: float = 12.0) -> bool:
    deadline = time.time() + timeout
    health_url = f"{url}/health"
    while time.time() < deadline:
        try:
            with urllib.request.urlopen(health_url, timeout=1.0) as resp:
                if resp.status == 200:
                    return True
        except Exception:
            time.sleep(0.25)
    return False


def main():
    parser = argparse.ArgumentParser(description="MarketMind DuoFace 21 Launcher")
    parser.add_argument("--check", action="store_true", help="Run startup diagnostics only")
    parser.add_argument("--no-browser", action="store_true", help="Do not auto-open the web browser")
    args = parser.parse_args()

    print("=" * 62)
    print("  MarketMind DuoFace 21  -  YH Retail Intelligence Platform")
    print("=" * 62)

    ok_py = check_python_version()
    ok_files = check_required_files()
    ok_deps = check_dependencies(ROOT_DIR / "requirements.txt")

    if not (ok_py and ok_files and ok_deps):
        sys.exit(1)

    try:
        from app import create_app

        flask_app = create_app()
        print("[OK] Configuration, SQLite database, and admin account initialized.")
    except Exception as exc:
        print(f"\n[ERROR] Failed to initialize MarketMind: {exc}")
        sys.exit(1)

    try:
        from app.services.file_converter import get_tesseract_status
        ocr = get_tesseract_status()
        if ocr["available"]:
            print(f"[OK] Image OCR ready: {ocr['version']} (languages: {', '.join(ocr['languages']) or 'eng'})")
        else:
            print(f"[INFO] Image OCR unavailable: install Tesseract from {ocr['install_url']} or set TESSERACT_CMD in .env.")
    except Exception:
        pass

    if args.check:
        print("\n[PASS] Diagnostic check completed successfully.")
        sys.exit(0)

    host = os.environ.get("HOST", "127.0.0.1")
    try:
        requested_port = int(os.environ.get("PORT", "5000"))
    except ValueError:
        requested_port = 5000

    port = find_available_port(host, requested_port, attempts=20)
    if port is None:
        print(f"[ERROR] No free port found in range {requested_port}-{requested_port + 19}.")
        sys.exit(1)
    if port != requested_port:
        print(f"[INFO] Port {requested_port} is busy; using available port {port} instead.")

    url = f"http://{host}:{port}"
    print(f"[OK] Starting MarketMind at: {url}")
    print("     Use STOP_MARKETMIND.bat or press Ctrl+C to stop cleanly.\n")
    _write_pid()

    def _open_when_ready():
        if wait_for_health(url, timeout=15.0):
            print(f"[OK] Health check passed at {url}/health")
            if not args.no_browser:
                try:
                    webbrowser.open(url)
                except Exception:
                    pass

    threading.Thread(target=_open_when_ready, daemon=True).start()

    def _handle_shutdown(_signum, _frame):
        print("\n[INFO] Shutting down MarketMind cleanly. Goodbye!")
        _remove_pid()
        sys.exit(0)

    signal.signal(signal.SIGINT, _handle_shutdown)
    if os.name != "nt" and hasattr(signal, "SIGTERM"):
        signal.signal(signal.SIGTERM, _handle_shutdown)

    try:
        flask_app.run(
            host=host,
            port=port,
            debug=os.environ.get("FLASK_DEBUG") == "1",
            use_reloader=False,
        )
    except KeyboardInterrupt:
        print("\n[INFO] MarketMind stopped cleanly.")
    except Exception as exc:
        print(f"\n[ERROR] Server stopped unexpectedly: {exc}")
        _remove_pid()
        sys.exit(1)
    finally:
        _remove_pid()


if __name__ == "__main__":
    main()
