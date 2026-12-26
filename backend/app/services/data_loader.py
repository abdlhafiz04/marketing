"""Read uploaded files (CSV, XLSX, XLS, TXT, JSON, PDF tables, OCR images),
describe data, and suggest column mapping (including Ethiopian/ETB column names).

Used by: upload_routes.py. Works together with file_converter.py and data_cleaner.py.
"""
import re

import pandas as pd

from app.services.file_converter import read_any_dataset_file
from app.utils.currency import detect_currencies_in_dataframe
from app.utils.errors import DataError
from app.utils.ethiopian_calendar import detect_calendar_from_series

STANDARD_FIELDS = {
    "transaction_id": {
        "label": "Transaction ID",
        "help": "Receipt or invoice number. Used to count sales and catch duplicates.",
        "synonyms": [
            "transactionid", "transid", "orderid", "invoiceid", "invoiceno",
            "receiptid", "receiptno", "saleid", "ordernumber", "invoicenumber",
            "refno", "referenceno", "ደረሰኝ",
        ],
    },
    "customer_id": {
        "label": "Customer ID",
        "help": "Used to group customers who shop in similar ways. Use a code, not a name.",
        "synonyms": [
            "customerid", "custid", "clientid", "customer", "customerno",
            "customernumber", "memberid", "buyerid", "ደንበኛ",
        ],
    },
    "product": {
        "label": "Product (name or ID)",
        "help": "Needed for best-selling products and items bought together.",
        "synonyms": [
            "productname", "product", "item", "itemname", "productid",
            "sku", "itemdescription", "description", "stockcode", "commodity",
            "ምርት", "እቃ",
        ],
    },
    "category": {
        "label": "Category",
        "help": "Group of similar products (for example Grains, Oil, Dairy, Drinks).",
        "synonyms": [
            "category", "productcategory", "department", "itemcategory", "producttype",
            "ምድብ",
        ],
    },
    "quantity": {
        "label": "Quantity",
        "help": "Number of items sold (negative numbers are kept as returns/refunds).",
        "synonyms": [
            "quantity", "qty", "units", "unitssold", "quantitysold", "ብዛት",
        ],
    },
    "unit_price": {
        "label": "Unit Price (ETB)",
        "help": "Selling price of one item.",
        "synonyms": [
            "unitprice", "price", "priceperunit", "sellingprice", "itemprice",
            "unitpriceetb", "priceetb", "pricebirr", "birrprice", "ዋጋ",
        ],
    },
    "date": {
        "label": "Transaction Date",
        "help": "Required. Supports Ethiopian Calendar (E.C.) and Gregorian (G.C.) dates.",
        "synonyms": [
            "transactiondate", "date", "orderdate", "saledate",
            "purchasedate", "invoicedate", "datetime", "timestamp",
            "dategc", "dateec", "ethiopiandate", "gregoriandate", "ቀን",
        ],
    },
    "total_amount": {
        "label": "Total Amount (ETB)",
        "help": "Total money for this line. If blank, we calculate Quantity × Unit Price.",
        "synonyms": [
            "totalamount", "total", "amount", "revenue", "sales",
            "linetotal", "totalprice", "totalsales", "salesamount",
            "totaletb", "amountetb", "totalbirr", "birr", "etb", "ጠቅላላ",
        ],
    },
    "unit_cost": {
        "label": "Unit Cost (optional)",
        "help": "Buying cost for one item. Used to see how much profit remains after costs.",
        "synonyms": [
            "unitcost", "cost", "costprice", "purchaseprice",
            "buyingprice", "wholesaleprice", "cogs", "unitcostetb", "costetb", "ወጪ",
        ],
    },
    "stock_qty": {
        "label": "Stock Quantity (optional)",
        "help": "Items currently on your shelf or in store. Used for low-stock warnings.",
        "synonyms": [
            "stockqty", "stockquantity", "stock", "inventory",
            "onhand", "qtyonhand", "availableqty", "ቀሪ",
        ],
    },
}

ID_COLUMNS = {"transaction_id": str, "customer_id": str}


def _normalize(name):
    """'Unit Price (ETB)' -> 'unitpriceetb'"""
    return re.sub(r"[^a-z0-9\u1200-\u137f]", "", str(name).lower())


def guess_column_mapping(columns):
    """Suggest which file column belongs to each standard field."""
    normalized = {column: _normalize(column) for column in columns}
    used = set()
    mapping = {}
    for field, info in STANDARD_FIELDS.items():
        mapping[field] = ""
        for synonym in info["synonyms"]:
            match = next((c for c, n in normalized.items() if n == synonym and c not in used), None)
            if match:
                mapping[field] = match
                used.add(match)
                break
        if not mapping[field]:
            # Secondary partial match for obvious names like "total_sales_etb"
            for synonym in info["synonyms"]:
                if len(synonym) < 4:
                    continue
                match = next((c for c, n in normalized.items() if synonym in n and c not in used), None)
                if match:
                    mapping[field] = match
                    used.add(match)
                    break
    return mapping


def read_dataset_file(path, extension, return_meta=False):
    """Read any supported file type. Everything is read as text first so IDs stay exact."""
    ext = str(extension).lower().lstrip(".")
    try:
        df, meta = read_any_dataset_file(path, ext)
    except DataError:
        raise
    except Exception as error:
        raise DataError(
            "We could not read this file. Check that it is a valid CSV, Excel, TXT, JSON, PDF table, or clear image."
        ) from error

    df = df.dropna(how="all").reset_index(drop=True)
    df.columns = [str(column).strip() for column in df.columns]
    if df.empty or len(df.columns) == 0:
        raise DataError("The uploaded file contains no usable rows or columns.")
    if return_meta:
        return df, meta
    return df


def profile_dataframe(df, guessed_mapping=None):
    """Return a short profile for the column mapping preview screen."""
    missing = []
    total = max(1, len(df))
    for col in df.columns:
        miss = int(df[col].isna().sum())
        missing.append({
            "column": col,
            "missing": miss,
            "percent": round(miss / total * 100, 1),
        })

    calendar_hint = {"detected": "unknown", "confidence": "none", "reason": ""}
    if guessed_mapping and guessed_mapping.get("date") and guessed_mapping["date"] in df.columns:
        calendar_hint = detect_calendar_from_series(df[guessed_mapping["date"]])
    currency_hint = detect_currencies_in_dataframe(df)

    return {
        "rows": len(df),
        "columns": df.shape[1],
        "column_names": list(df.columns),
        "duplicate_rows": int(df.duplicated().sum()),
        "missing": missing,
        "calendar_hint": calendar_hint,
        "currency_hint": currency_hint,
    }


def save_processed(df, path):
    df.to_csv(path, index=False)


def load_processed(path):
    df = pd.read_csv(path, dtype=ID_COLUMNS, parse_dates=["date"])
    return df
