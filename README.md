# MarketMind DuoFace 21 — Full-Stack (Node.js/Express + Vite/React)

```
.
├── backend/    # Node.js + Express REST API (built-in SQLite) + original Python files preserved
└── frontend/   # Vite + React frontend connected to backend via /api proxy
```

## Quick Start (Requires Only Node.js 22.5+)

### 1. Start the Backend (Port 5000)
```powershell
cd backend
npm install
npm run dev
```

### 2. Start the Vite Frontend (Port 5173)
```powershell
cd frontend
npm install
npm run dev
```

Open **http://localhost:5173** in your browser. Vite proxies `/api/*` and `/health` to `http://127.0.0.1:5000` with `HttpOnly` session cookies.

### One-Click Launcher (Windows)
Run `START_FULLSTACK.bat` to open both servers automatically.
