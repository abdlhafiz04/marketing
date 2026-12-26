# Ethiopian Data Sources & Honest Dataset Documentation

This document records the real public Ethiopian datasets researched for MarketMind, their licences, coverage, intended analytical use, and limitations.

**Important:** Public open data portals do **not** publish private customer-level Ethiopian supermarket POS transactions. For customer segmentation, RFM, forecasting, and market-basket training inside MarketMind, we keep synthetic practice datasets clearly labelled and **separate** from customer uploads.

## 1. Real Public Ethiopian Reference Datasets

| Dataset | Publisher / Source | Licence | Collection Period | Geographic Coverage | Available Features | Intended Use | Limitations |
| --- | --- | --- | --- | --- | --- | --- | --- |
| **Consumer Price Index (CPI)** | Ethiopian Statistical Service (ESS) — https://ess.gov.et/price/ | Public official statistics (ESS) | Monthly releases (through Nov 2026) | National & regional Ethiopia | Monthly general, food, and non-food CPI, inflation rates by expenditure group | Macro inflation context, comparing retail price growth against national food inflation | Aggregate monthly index only; **no** transaction IDs, customer IDs, quantities, or unit costs |
| **Ethiopia — Food Prices** | World Food Programme (WFP) via HDX — https://data.humdata.org/dataset/wfp-food-prices-for-ethiopia | CC BY-IGO | Jan 2000 – Nov 2026 | Addis Ababa, Amhara, Dire Dawa, Tigray, and other Ethiopian markets | Commodity name, market, region, currency (`ETB`), retail/wholesale prices, date | Regional retail price benchmarking for staple foods (teff, wheat, maize, oil, sugar) | Market-level monthly/weekly commodity averages; **not** supermarket POS receipts |
| **Ethiopia — Real Time Prices (RTFP/RTFX)** | World Bank Group via HDX — https://data.humdata.org/dataset/ethiopia-real-time-prices | CC BY | Jan 2007 – Aug 2026 | Market-level Ethiopia | Modeled monthly food price estimates (`RTFP`) and currency exchange rate estimates (`RTFX`) | Long-run price trend reference & inflation modeling | Modeled estimates, not observed store receipts; never hard-coded as live FX rates inside MarketMind |
| **Ethiopia — Food Prices (FAOSTAT)** | FAO via HDX — https://data.humdata.org/dataset/eth-faostat-food-prices | CC BY-IGO | Jan 1993 – Dec 2025 | National Ethiopia | Consumer price indices, producer prices, deflators, historical exchange rates | Macro agricultural & food price research | Annual/monthly national aggregates only; **not** customer-level retail transactions |

## 2. Why Real POS Data Cannot Be Bundled

Real Ethiopian supermarket POS logs contain commercially sensitive pricing, supplier costs, and customer purchase histories. Bundling scraped or unauthorized commercial data would violate privacy and licensing terms.

## 3. Clearly Labelled Synthetic Ethiopian Practice Datasets

These files are provided **strictly for practice, demos, and automated testing**:

- `data/sample_ethiopia_supermarket.csv` — **SYNTHETIC_PRACTICE_DATA** (~1,800 transactions, ETB prices, authentic Ethiopian supermarket products such as Magna Teff, Shiro Powder, Berbere, Cooking Oil 5L, Yirgacheffe Coffee, Shola Milk, Sugar, Pasta, Red Lentils, Injera Pack, bottled water, soap, and detergent; includes `date` (G.C.), `date_ec` (E.C.), `unit_cost`, `quantity`, `total_amount`, `customer_id`, `transaction_id`, and realistic refund/return rows).
- `data/sample_ethiopia_ec_dates.csv` — **SYNTHETIC_PRACTICE_DATA** (120 rows whose `date_ec` column uses Ethiopian Calendar dates including **Meskerem 1** New Year and **Pagume 5 / Pagume 6** leap-year boundary rows to verify EC → GC conversion).
- `data/sample_data.csv` & `data/sample_inventory.csv` — Legacy internal synthetic datasets retained for backward compatibility with existing tests.

**Rules enforced by MarketMind:**
1. Synthetic datasets are never claimed to be real supermarket records.
2. Sample datasets are never automatically merged with a customer's real uploads.
3. Unrelated macro datasets (CPI / WFP) are never joined with POS transactions to produce misleading customer or profit metrics.
