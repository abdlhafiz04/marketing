# MarketMind — Customer User Guide

Project authors: **Yehya Oumer** and **Hamza Nasir**  
Release: `MarketMind_Duo_face2.zip`

## 1. Creating Your Account
1. Open MarketMind and click **Create Account** (`/register`).
2. Enter your full name, business name, business size (`micro`, `small`, `medium`, `large`), email address, optional phone number, and a password (at least 8 characters).
3. Immediately after registering, MarketMind displays your **Private Recovery Code** **once**. Use **Copy Code**, **Download .txt**, or **Print** to save it safely. It will never be shown again.

## 2. Signing In & Recovering Your Password
- Sign in at `/login` using your email and password.
- If you forget your password, open **Forgot your password?** (`/forgot-password`), enter your registered email, your private recovery code, and your new password. Your old recovery code is invalidated and a **replacement recovery code** is displayed once.
- If you lose both your password and recovery code, contact the MarketMind administrator to issue a replacement recovery code.

## 3. Managing Your Workspace
- From `/workspace`, view your uploaded datasets, report history, and active dataset.
- Upload sales CSV or Excel files at `/upload` and map columns (including refund-aware quantities and **Date Format**: `Auto`, `DD/MM/YYYY`, or `MM/DD/YYYY`).
- Rename any of your projects inline or delete datasets you no longer need. All data is strictly isolated to your account.

## 4. Separate Inventory CSV Upload
- Visit `/inventory` and upload a product-level CSV/Excel file via `/inventory/upload` with columns: `Product Name`, `Category`, `Stock Quantity`, and `Reorder Level`.
- Uploaded inventory stays linked only to your active dataset and never mixes with other customers' data.

## 5. Analytics, Reports & Preferences
- Explore **Dashboard**, **Sales Analytics**, **Customer Segmentation** (RFM + K-Means), **Sales Forecasting**, **Inventory**, **Profitability**, **Market Basket**, and **Insights**.
- Export localized Excel (`.xlsx`) or PDF (`.pdf`) reports from `/reports`.
- Switch languages (**English**, **Amharic**, **Arabic RTL**, **Afaan Oromoo**) from the top bar or save defaults at `/account`.
- To permanently remove your account and all associated datasets/reports, use **Delete Account** at `/account` with password confirmation.
