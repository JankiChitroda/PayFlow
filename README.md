# PayFlow — Digital Wallet & Ledger System

PayFlow is a full-stack digital wallet web application built with **Python (Flask)**, **SQLite**, and **Tailwind CSS**. It supports user authentication, wallet top-ups, peer-to-peer transfers, shop payments, and real-time transaction tracking backed by idempotency keys, atomic concurrency control, and an append-only ledger.

---

## Quick Start & Demo Credentials

### Demo Login Account
Use the pre-seeded primary account to test the full end-to-end flow immediately:
- **Email:** `janki@payflow.in`
- **Password:** `Pass@123`

*(Additional seeded recipients for P2P transfers: `rahul@payflow.in` / `USR-1002` and `priya@payflow.in` / `USR-1003`, password `Pass@123`. You can also register a brand-new user from the login page.)*

### Recommended Testing Walkthrough
1. **Login (`/login`):** Sign in with **`janki@payflow.in` / `Pass@123`** to land on **`/dashboard`**.
2. **Dashboard (`/dashboard`):** View your live wallet balance, quick action shortcuts, total money added/sent/spent, and recent transactions.
3. **Payments (`/payments`):**
   - **Add Money:** Top up your wallet from a linked demo bank account.
   - **Send Money:** Transfer funds to another user (e.g., `rahul@payflow.in` or `priya@payflow.in`).
   - **Pay Shop:** Pay registered merchants (`Coffee House`, `Grocery Store`, `Food Corner`, `Fashion Store`).
4. **Transactions (`/transactions`):** Filter by search query, type, or status, inspect full receipt details, and copy transaction IDs.

---

## Installation & Running Locally

1. **Clone the repository:**
   ```bash
   git clone [https://github.com/JankiChitroda/PayFlow.git](https://github.com/JankiChitroda/PayFlow.git)
   cd PayFlow
