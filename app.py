import json
import os
import sqlite3
import uuid
from datetime import datetime
from functools import wraps
from flask import (
    Flask,
    g,
    jsonify,
    redirect,
    render_template,
    request,
    session,
    url_for,
)
from werkzeug.security import check_password_hash, generate_password_hash

app = Flask(__name__)
app.secret_key = os.environ.get("SECRET_KEY", "payflow-dev-secret-change-in-prod")
DB_PATH = os.path.join(os.path.dirname(os.path.abspath(__file__)), "payflow.db")

DEMO_MERCHANTS = [
    {"id": "MERCH-COFFEE", "name": "Coffee House", "category": "Cafe & Beverages"},
    {"id": "MERCH-GROCERY", "name": "Grocery Store", "category": "Daily Essentials"},
    {"id": "MERCH-FOOD", "name": "Food Corner", "category": "Restaurant"},
    {"id": "MERCH-FASHION", "name": "Fashion Store", "category": "Apparel"},
]


def get_db():
    if "db" not in g:
        conn = sqlite3.connect(DB_PATH, timeout=10.0, isolation_level=None)
        conn.row_factory = sqlite3.Row
        conn.execute("PRAGMA foreign_keys = ON;")
        g.db = conn
    return g.db


@app.teardown_appcontext
def close_db(error):
    db = g.pop("db", None)
    if db is not None:
        db.close()


def init_db():
    db = get_db()
    db.executescript(
        """
        CREATE TABLE IF NOT EXISTS users (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            user_code TEXT UNIQUE NOT NULL,
            full_name TEXT NOT NULL,
            email TEXT UNIQUE NOT NULL,
            password_hash TEXT NOT NULL,
            role TEXT NOT NULL DEFAULT 'user',
            balance REAL NOT NULL DEFAULT 0.0 CHECK (balance >= 0),
            created_at TEXT NOT NULL
        );

        CREATE TABLE IF NOT EXISTS transactions (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            txn_ref TEXT UNIQUE NOT NULL,
            user_id INTEGER NOT NULL,
            counterparty_user_id INTEGER,
            counterparty_name TEXT NOT NULL,
            txn_type TEXT NOT NULL, -- 'MONEY_ADDED', 'MONEY_SENT', 'MONEY_RECEIVED', 'SHOP_PAYMENT'
            amount REAL NOT NULL CHECK (amount > 0),
            direction TEXT NOT NULL, -- 'CREDIT' or 'DEBIT'
            status TEXT NOT NULL DEFAULT 'SUCCESS', -- 'SUCCESS', 'FAILED', 'PENDING'
            payment_method TEXT NOT NULL DEFAULT 'PayFlow Wallet',
            note TEXT DEFAULT '',
            created_at TEXT NOT NULL,
            FOREIGN KEY (user_id) REFERENCES users (id)
        );

        CREATE TABLE IF NOT EXISTS ledger_entries (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            txn_ref TEXT NOT NULL,
            account_user_id INTEGER NOT NULL,
            entry_type TEXT NOT NULL, -- 'DEBIT' or 'CREDIT'
            amount REAL NOT NULL CHECK (amount > 0),
            balance_after REAL NOT NULL CHECK (balance_after >= 0),
            created_at TEXT NOT NULL
        );

        CREATE TABLE IF NOT EXISTS idempotency_keys (
            idempotency_key TEXT PRIMARY KEY,
            user_id INTEGER NOT NULL,
            endpoint TEXT NOT NULL,
            response_json TEXT,
            created_at TEXT NOT NULL
        );
        """
    )

    now = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
    seed_users = [
        ("USR-1001", "Janki Chitroda", "janki@payflow.in", "Pass@123", "user", 25450.00),
        ("USR-1002", "Rahul Sharma", "rahul@payflow.in", "Pass@123", "user", 8500.00),
        ("USR-1003", "Priya Patel", "priya@payflow.in", "Pass@123", "user", 6200.00),
        ("USR-2001", "Coffee House", "coffee@merchant.payflow.in", "Pass@123", "merchant", 15000.00),
        ("USR-2002", "Grocery Store", "grocery@merchant.payflow.in", "Pass@123", "merchant", 22000.00),
        ("USR-2003", "Food Corner", "food@merchant.payflow.in", "Pass@123", "merchant", 11000.00),
        ("USR-2004", "Fashion Store", "fashion@merchant.payflow.in", "Pass@123", "merchant", 18000.00),
    ]

    for code, name, email, raw_pw, role, bal in seed_users:
        db.execute(
            """
            INSERT OR IGNORE INTO users (user_code, full_name, email, password_hash, role, balance, created_at)
            VALUES (?, ?, ?, ?, ?, ?, ?)
            """,
            (code, name, email.lower(), generate_password_hash(raw_pw), role, bal, now),
        )

    janki = db.execute("SELECT id, balance FROM users WHERE email = 'janki@payflow.in'").fetchone()
    if janki:
        existing_txns = db.execute(
            "SELECT COUNT(*) AS cnt FROM transactions WHERE user_id = ?", (janki["id"],)
        ).fetchone()["cnt"]
        if existing_txns == 0:
            sample_rows = [
                ("TXN-20261209-001", janki["id"], None, "Bank Deposit", "MONEY_ADDED", 5000.0, "CREDIT", "SUCCESS", "Demo Bank •••• 4567", "09 Dec · 10:30 AM"),
                ("TXN-20261209-002", janki["id"], None, "Rahul Sharma", "MONEY_SENT", 500.0, "DEBIT", "SUCCESS", "PayFlow Wallet", "09 Dec · 11:15 AM"),
                ("TXN-20261209-003", janki["id"], None, "Coffee House", "SHOP_PAYMENT", 250.0, "DEBIT", "SUCCESS", "PayFlow Wallet", "09 Dec · 11:45 AM"),
                ("TXN-20261209-004", janki["id"], None, "Priya Patel", "MONEY_SENT", 2000.0, "DEBIT", "FAILED", "PayFlow Wallet", "09 Dec · 12:00 PM"),
            ]
            for row in sample_rows:
                db.execute(
                    """
                    INSERT OR IGNORE INTO transactions
                    (txn_ref, user_id, counterparty_user_id, counterparty_name, txn_type, amount, direction, status, payment_method, created_at)
                    VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                    """,
                    row,
                )


def login_required(f):
    @wraps(f)
    def decorated(*args, **kwargs):
        if "user_id" not in session:
            if request.is_json:
                return jsonify({"error": "Unauthorized"}), 401
            return redirect(url_for("login"))
        return f(*args, **kwargs)

    return decorated


def get_current_user():
    uid = session.get("user_id")
    if not uid:
        return None
    return get_db().execute("SELECT * FROM users WHERE id = ?", (uid,)).fetchone()


def get_idempotency_key():
    return (
        request.headers.get("Idempotency-Key")
        or (request.get_json(silent=True) or {}).get("idempotency_key")
        or request.form.get("idempotency_key")
    )


# ----------------- AUTH & PAGE ROUTES -----------------


@app.route("/")
def index():
    return render_template("login.html", error=None, message=None)


@app.route("/login", methods=["GET", "POST"])
def login():
    if request.method == "GET":
        return render_template("login.html", error=None, message=None)

    data = request.get_json(silent=True) or request.form
    email = (data.get("email") or "").strip().lower()
    password = data.get("password") or ""

    user = get_db().execute("SELECT * FROM users WHERE email = ?", (email,)).fetchone()
    if not user or not check_password_hash(user["password_hash"], password):
        if request.is_json:
            return jsonify({"ok": False, "error": "Invalid email or password"}), 401
        return render_template("login.html", error="Invalid email or password.", message=None)

    session.clear()
    session["user_id"] = user["id"]
    session["user_name"] = user["full_name"]
    session["user_email"] = user["email"]

    if request.is_json:
        return jsonify({"ok": True, "redirect": url_for("dashboard")})
    return redirect(url_for("dashboard"))


@app.route("/register", methods=["POST"])
def register():
    data = request.get_json(silent=True) or request.form
    full_name = (data.get("full_name") or data.get("name") or "").strip()
    email = (data.get("email") or "").strip().lower()
    password = data.get("password") or ""

    if not full_name or not email or len(password) < 4:
        msg = "Please provide your name, valid email, and password (min 4 chars)."
        if request.is_json:
            return jsonify({"ok": False, "error": msg}), 400
        return render_template("login.html", error=msg, message=None)

    db = get_db()
    existing = db.execute("SELECT id FROM users WHERE email = ?", (email,)).fetchone()
    if existing:
        msg = "An account with this email already exists."
        if request.is_json:
            return jsonify({"ok": False, "error": msg}), 409
        return render_template("login.html", error=msg, message=None)

    user_code = f"USR-{uuid.uuid4().hex[:6].upper()}"
    now = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
    db.execute("BEGIN IMMEDIATE")
    try:
        cur = db.execute(
            """
            INSERT INTO users (user_code, full_name, email, password_hash, role, balance, created_at)
            VALUES (?, ?, ?, ?, 'user', 0.0, ?)
            """,
            (user_code, full_name, email, generate_password_hash(password), now),
        )
        db.execute("COMMIT")
    except Exception as exc:
        db.execute("ROLLBACK")
        if request.is_json:
            return jsonify({"ok": False, "error": str(exc)}), 500
        return render_template("login.html", error="Registration failed.", message=None)

    session.clear()
    session["user_id"] = cur.lastrowid
    session["user_name"] = full_name
    session["user_email"] = email

    if request.is_json:
        return jsonify({"ok": True, "redirect": url_for("dashboard")})
    return redirect(url_for("dashboard"))


@app.route("/logout")
def logout():
    session.clear()
    return redirect(url_for("login"))


@app.route("/dashboard")
@login_required
def dashboard():
    user = get_current_user()
    db = get_db()

    txns = db.execute(
        "SELECT * FROM transactions WHERE user_id = ? ORDER BY id DESC",
        (user["id"],),
    ).fetchall()

    total_added = sum(r["amount"] for r in txns if r["txn_type"] == "MONEY_ADDED" and r["status"] == "SUCCESS")
    total_sent = sum(r["amount"] for r in txns if r["txn_type"] == "MONEY_SENT" and r["status"] == "SUCCESS")
    total_shop = sum(r["amount"] for r in txns if r["txn_type"] == "SHOP_PAYMENT" and r["status"] == "SUCCESS")

    return render_template(
        "dashboard.html",
        user=dict(user),
        balance=user["balance"],
        total_added=total_added,
        total_sent=total_sent,
        total_shop=total_shop,
        recent_transactions=[dict(r) for r in txns[:5]],
    )


@app.route("/payments")
@login_required
def payments():
    user = get_current_user()
    merchants = get_db().execute(
        "SELECT id, user_code, full_name, email FROM users WHERE role = 'merchant'"
    ).fetchall()
    return render_template(
        "payments.html",
        user=dict(user),
        balance=user["balance"],
        merchants=[dict(m) for m in merchants] or DEMO_MERCHANTS,
    )


@app.route("/transactions")
@login_required
def transactions_page():
    user = get_current_user()
    db = get_db()
    txns = db.execute(
        "SELECT * FROM transactions WHERE user_id = ? ORDER BY id DESC",
        (user["id"],),
    ).fetchall()
    txn_list = [dict(r) for r in txns]

    total_count = len(txn_list)
    money_received = sum(
        r["amount"] for r in txn_list if r["direction"] == "CREDIT" and r["status"] == "SUCCESS"
    )
    money_sent = sum(
        r["amount"] for r in txn_list if r["direction"] == "DEBIT" and r["status"] == "SUCCESS"
    )
    successful_count = sum(1 for r in txn_list if r["status"] == "SUCCESS")

    return render_template(
        "trans_history.html",
        user=dict(user),
        balance=user["balance"],
        transactions=txn_list,
        summary={
            "total_transactions": total_count,
            "money_received": money_received,
            "money_sent": money_sent,
            "successful_payments": successful_count,
        },
    )


# ----------------- WALLET & PAYMENT APIS -----------------


def _check_idempotency(db, idem_key, user_id, endpoint):
    if not idem_key:
        return None
    row = db.execute(
        "SELECT response_json FROM idempotency_keys WHERE idempotency_key = ? AND user_id = ? AND endpoint = ?",
        (idem_key, user_id, endpoint),
    ).fetchone()
    return row["response_json"] if row else None


def _save_idempotency(db, idem_key, user_id, endpoint, payload_str):
    if idem_key:
        db.execute(
            """
            INSERT OR IGNORE INTO idempotency_keys (idempotency_key, user_id, endpoint, response_json, created_at)
            VALUES (?, ?, ?, ?, ?)
            """,
            (idem_key, user_id, endpoint, payload_str, datetime.now().strftime("%Y-%m-%d %H:%M:%S")),
        )


@app.route("/api/wallet/add-money", methods=["POST"])
@login_required
def api_add_money():
    user = get_current_user()
    data = request.get_json(silent=True) or request.form
    idem_key = get_idempotency_key()

    try:
        amount = round(float(data.get("amount", 0)), 2)
    except (TypeError, ValueError):
        return jsonify({"ok": False, "error": "Invalid amount"}), 400

    if amount <= 0:
        return jsonify({"ok": False, "error": "Amount must be greater than ₹0"}), 400

    db = get_db()
    existing = _check_idempotency(db, idem_key, user["id"], "add-money")
    if existing:
        return existing, 200, {"Content-Type": "application/json", "X-Idempotent-Replay": "true"}

    now = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
    txn_ref = f"TXN-{datetime.now().strftime('%Y%m%d')}-{uuid.uuid4().hex[:6].upper()}"

    db.execute("BEGIN IMMEDIATE")
    try:
        db.execute(
            "UPDATE users SET balance = ROUND(balance + ?, 2) WHERE id = ?",
            (amount, user["id"]),
        )
        new_bal = db.execute("SELECT balance FROM users WHERE id = ?", (user["id"],)).fetchone()["balance"]

        db.execute(
            """
            INSERT INTO transactions
            (txn_ref, user_id, counterparty_user_id, counterparty_name, txn_type, amount, direction, status, payment_method, created_at)
            VALUES (?, ?, NULL, 'Bank Deposit', 'MONEY_ADDED', ?, 'CREDIT', 'SUCCESS', 'Demo Bank •••• 4567', ?)
            """,
            (txn_ref, user["id"], amount, now),
        )
        db.execute(
            """
            INSERT INTO ledger_entries (txn_ref, account_user_id, entry_type, amount, balance_after, created_at)
            VALUES (?, ?, 'CREDIT', ?, ?, ?)
            """,
            (txn_ref, user["id"], amount, new_bal, now),
        )

        resp_body = json.dumps({
            "ok": True,
            "txn_ref": txn_ref,
            "amount_added": amount,
            "new_balance": new_bal,
            "message": f"Money Added Successfully! +₹{amount:.2f}",
        })
        _save_idempotency(db, idem_key, user["id"], "add-money", resp_body)
        db.execute("COMMIT")
        return resp_body, 200, {"Content-Type": "application/json"}
    except Exception as exc:
        db.execute("ROLLBACK")
        return jsonify({"ok": False, "error": str(exc)}), 500


@app.route("/api/wallet/send-money", methods=["POST"])
@login_required
def api_send_money():
    sender = get_current_user()
    data = request.get_json(silent=True) or request.form
    idem_key = get_idempotency_key()

    receiver_query = (data.get("receiver") or data.get("email") or data.get("user_code") or "").strip().lower()
    try:
        amount = round(float(data.get("amount", 0)), 2)
    except (TypeError, ValueError):
        return jsonify({"ok": False, "error": "Invalid amount"}), 400

    if amount <= 0:
        return jsonify({"ok": False, "error": "Amount must be greater than ₹0"}), 400
    if not receiver_query:
        return jsonify({"ok": False, "error": "Receiver email or user ID is required"}), 400

    db = get_db()
    existing = _check_idempotency(db, idem_key, sender["id"], "send-money")
    if existing:
        return existing, 200, {"Content-Type": "application/json", "X-Idempotent-Replay": "true"}

    receiver = db.execute(
        "SELECT * FROM users WHERE LOWER(email) = ? OR LOWER(user_code) = ?",
        (receiver_query, receiver_query),
    ).fetchone()

    if not receiver:
        return jsonify({"ok": False, "error": "Recipient not found"}), 404
    if receiver["id"] == sender["id"]:
        return jsonify({"ok": False, "error": "Cannot send money to yourself"}), 400

    now = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
    txn_ref = f"TXN-{datetime.now().strftime('%Y%m%d')}-{uuid.uuid4().hex[:6].upper()}"

    db.execute("BEGIN IMMEDIATE")
    try:
        cur = db.execute(
            "UPDATE users SET balance = ROUND(balance - ?, 2) WHERE id = ? AND balance >= ?",
            (amount, sender["id"], amount),
        )
        if cur.rowcount == 0:
            db.execute("ROLLBACK")
            return jsonify({"ok": False, "error": "Insufficient balance"}), 400

        db.execute(
            "UPDATE users SET balance = ROUND(balance + ?, 2) WHERE id = ?",
            (amount, receiver["id"]),
        )

        sender_bal = db.execute("SELECT balance FROM users WHERE id = ?", (sender["id"],)).fetchone()["balance"]
        receiver_bal = db.execute("SELECT balance FROM users WHERE id = ?", (receiver["id"],)).fetchone()["balance"]

        db.execute(
            """
            INSERT INTO transactions
            (txn_ref, user_id, counterparty_user_id, counterparty_name, txn_type, amount, direction, status, payment_method, created_at)
            VALUES (?, ?, ?, ?, 'MONEY_SENT', ?, 'DEBIT', 'SUCCESS', 'PayFlow Wallet', ?)
            """,
            (txn_ref, sender["id"], receiver["id"], receiver["full_name"], amount, now),
        )
        db.execute(
            """
            INSERT INTO ledger_entries (txn_ref, account_user_id, entry_type, amount, balance_after, created_at)
            VALUES (?, ?, 'DEBIT', ?, ?, ?)
            """,
            (txn_ref, sender["id"], amount, sender_bal, now),
        )

        db.execute(
            """
            INSERT INTO transactions
            (txn_ref, user_id, counterparty_user_id, counterparty_name, txn_type, amount, direction, status, payment_method, created_at)
            VALUES (?, ?, ?, ?, 'MONEY_RECEIVED', ?, 'CREDIT', 'SUCCESS', 'PayFlow Wallet', ?)
            """,
            (f"{txn_ref}-CR", receiver["id"], sender["id"], sender["full_name"], amount, now),
        )
        db.execute(
            """
            INSERT INTO ledger_entries (txn_ref, account_user_id, entry_type, amount, balance_after, created_at)
            VALUES (?, ?, 'CREDIT', ?, ?, ?)
            """,
            (txn_ref, receiver["id"], amount, receiver_bal, now),
        )

        resp_body = json.dumps({
            "ok": True,
            "txn_ref": txn_ref,
            "recipient": receiver["full_name"],
            "amount_sent": amount,
            "new_balance": sender_bal,
            "message": f"Payment Successful! ₹{amount:.2f} sent to {receiver['full_name']}",
        })
        _save_idempotency(db, idem_key, sender["id"], "send-money", resp_body)
        db.execute("COMMIT")
        return resp_body, 200, {"Content-Type": "application/json"}
    except Exception as exc:
        db.execute("ROLLBACK")
        return jsonify({"ok": False, "error": str(exc)}), 500


@app.route("/api/wallet/pay-shop", methods=["POST"])
@login_required
def api_pay_shop():
    payer = get_current_user()
    data = request.get_json(silent=True) or request.form
    idem_key = get_idempotency_key()

    merchant_name = (data.get("merchant") or data.get("merchant_name") or "").strip()
    try:
        amount = round(float(data.get("amount", 0)), 2)
    except (TypeError, ValueError):
        return jsonify({"ok": False, "error": "Invalid amount"}), 400

    if not merchant_name:
        return jsonify({"ok": False, "error": "Please select a merchant"}), 400
    if amount <= 0:
        return jsonify({"ok": False, "error": "Amount must be greater than ₹0"}), 400

    db = get_db()
    existing = _check_idempotency(db, idem_key, payer["id"], "pay-shop")
    if existing:
        return existing, 200, {"Content-Type": "application/json", "X-Idempotent-Replay": "true"}

    merchant_user = db.execute(
        "SELECT * FROM users WHERE role = 'merchant' AND LOWER(full_name) = ?",
        (merchant_name.lower(),),
    ).fetchone()

    now = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
    txn_ref = f"TXN-{datetime.now().strftime('%Y%m%d')}-{uuid.uuid4().hex[:6].upper()}"

    db.execute("BEGIN IMMEDIATE")
    try:
        cur = db.execute(
            "UPDATE users SET balance = ROUND(balance - ?, 2) WHERE id = ? AND balance >= ?",
            (amount, payer["id"], amount),
        )
        if cur.rowcount == 0:
            db.execute("ROLLBACK")
            return jsonify({"ok": False, "error": "Insufficient wallet balance"}), 400

        payer_bal = db.execute("SELECT balance FROM users WHERE id = ?", (payer["id"],)).fetchone()["balance"]

        if merchant_user:
            db.execute(
                "UPDATE users SET balance = ROUND(balance + ?, 2) WHERE id = ?",
                (amount, merchant_user["id"]),
            )
            merch_bal = db.execute("SELECT balance FROM users WHERE id = ?", (merchant_user["id"],)).fetchone()["balance"]
            db.execute(
                """
                INSERT INTO ledger_entries (txn_ref, account_user_id, entry_type, amount, balance_after, created_at)
                VALUES (?, ?, 'CREDIT', ?, ?, ?)
                """,
                (txn_ref, merchant_user["id"], amount, merch_bal, now),
            )

        db.execute(
            """
            INSERT INTO transactions
            (txn_ref, user_id, counterparty_user_id, counterparty_name, txn_type, amount, direction, status, payment_method, created_at)
            VALUES (?, ?, ?, ?, 'SHOP_PAYMENT', ?, 'DEBIT', 'SUCCESS', 'PayFlow Wallet', ?)
            """,
            (txn_ref, payer["id"], merchant_user["id"] if merchant_user else None, merchant_name, amount, now),
        )
        db.execute(
            """
            INSERT INTO ledger_entries (txn_ref, account_user_id, entry_type, amount, balance_after, created_at)
            VALUES (?, ?, 'DEBIT', ?, ?, ?)
            """,
            (txn_ref, payer["id"], amount, payer_bal, now),
        )

        resp_body = json.dumps({
            "ok": True,
            "txn_ref": txn_ref,
            "merchant": merchant_name,
            "amount_paid": amount,
            "new_balance": payer_bal,
            "message": f"Payment Completed! ₹{amount:.2f} paid to {merchant_name}",
        })
        _save_idempotency(db, idem_key, payer["id"], "pay-shop", resp_body)
        db.execute("COMMIT")
        return resp_body, 200, {"Content-Type": "application/json"}
    except Exception as exc:
        db.execute("ROLLBACK")
        return jsonify({"ok": False, "error": str(exc)}), 500


@app.route("/api/transactions/<txn_ref>")
@login_required
def api_transaction_detail(txn_ref):
    user = get_current_user()
    row = get_db().execute(
        "SELECT * FROM transactions WHERE txn_ref = ? AND user_id = ?",
        (txn_ref, user["id"]),
    ).fetchone()
    if not row:
        return jsonify({"ok": False, "error": "Transaction not found"}), 404
    return jsonify({"ok": True, "transaction": dict(row)})


with app.app_context():
    init_db()


if __name__ == "__main__":
    app.secret_key = os.environ.get("SECRET_KEY", uuid.uuid4().hex)
    app.run(debug=True, port=5000)