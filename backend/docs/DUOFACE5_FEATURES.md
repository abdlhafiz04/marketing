# MarketMind DuoFace 7 — Active Modules & Corrections

- **Removed completely:** AI Business Assistant, Business Health Score, and Customer Lifetime Value (CLV).
- **Preserved:** Customer Segmentation (RFM + K-Means), Sales Forecasting, Inventory Analytics, Profitability Analysis, Market Basket Analysis, Anomaly Detection, Data Quality Checker, Dataset Comparison, Notifications, What-If Simulator, Reports & Downloads, Multilingual Support (`en`, `am`, `ar` RTL, `om`), Dark/Light/System Theme, and Administrator Portal.
- **Dataset Comparison:** Uses independent persistent `compare_dataset_a_id` / `compare_dataset_b_id` references in SQLite (`customers`) synced with session.
- **Reports & Downloads:** 14 implemented reports across Sales (5), Customer (2), Business (4), and Data (3) in PDF, Excel (`.xlsx`), and CSV formats.
- **Navigation:** Collapsible desktop rail + mobile drawer with visible close button, backdrop, and scroll lock; zero unexpected jumps on navigation.
