import os
import re
import math
from datetime import date, datetime

from flask import Flask, g, jsonify, request
from backend.regex_parser import categorize
from backend import analytics, db

app = Flask(__name__)
app.config["MAX_CONTENT_LENGTH"] = 16 * 1024       # 16 KB max request body

CATEGORIES = ["Food", "Groceries", "Transport", "Shopping", "Bills", "Entertainment",
              "Health", "Income", "Refund", "Uncategorized"]

DEFAULT_ORIGINS = {
    "http://localhost:5173",
    "http://127.0.0.1:5173",
    "http://localhost:4173",
    "http://127.0.0.1:4173",
}
ALLOWED_ORIGINS = {
    o.strip() for o in os.environ.get("ALLOWED_ORIGINS", "").split(",") if o.strip()
} or DEFAULT_ORIGINS

_db_initialized = False


def today():
    """Real date, unless you set TODAY=2026-10-28 (handy because the demo data ends then)."""
    env = os.environ.get("TODAY")
    return datetime.strptime(env, "%Y-%m-%d").date() if env else date.today()


def connection():
    global _db_initialized
    if "db" not in g:
        g.db = db.connect()
        if not _db_initialized:
            db.init(g.db)
            _db_initialized = True
    return g.db


@app.teardown_appcontext
def close_connection(_exc):
    con = g.pop("db", None)
    if con is not None:
        con.close()


@app.after_request
def add_security_and_cors_headers(resp):
    origin = request.headers.get("Origin")
    if origin in ALLOWED_ORIGINS:
        resp.headers["Access-Control-Allow-Origin"] = origin
        resp.headers["Vary"] = "Origin"
    resp.headers["Access-Control-Allow-Methods"] = "GET, POST, OPTIONS"
    resp.headers["Access-Control-Allow-Headers"] = "Content-Type"
    resp.headers["X-Content-Type-Options"] = "nosniff"
    resp.headers["X-Frame-Options"] = "DENY"
    resp.headers["Referrer-Policy"] = "no-referrer"
    resp.headers["Cache-Control"] = "no-store"
    return resp


@app.errorhandler(400)
def bad_request(_err):
    return jsonify({"error": "bad request"}), 400


@app.errorhandler(404)
def not_found(_err):
    return jsonify({"error": "not found"}), 404


@app.errorhandler(405)
def method_not_allowed(_err):
    return jsonify({"error": "method not allowed"}), 405


@app.errorhandler(413)
def payload_too_large(_err):
    return jsonify({"error": "request payload too large"}), 413


@app.errorhandler(500)
def internal_error(_err):
    return jsonify({"error": "internal server error"}), 500


@app.get("/api/overview")
def overview():
    con, t = connection(), today()
    df = analytics.load_debits(con)
    if not db.get_budgets(con):                  # first run: create sensible budgets from your history
        for cat, limit in analytics.default_budgets(df, t).items():
            db.set_budget(con, cat, limit)
    budgets = db.get_budgets(con)
    month = df[(df.date.dt.year == t.year) & (df.date.dt.month == t.month)]
    spent = month.groupby("category").amount.sum().to_dict()
    daily = analytics.daily_totals(df, t.year, t.month).iloc[:t.day]
    return jsonify({
        "today": t.isoformat(),
        "forecast": analytics.forecast_month(df, t),
        "total_budget": sum(budgets.values()),
        "alerts": analytics.category_alerts(df, budgets, t),
        "categories": [{"category": c, "spent": round(spent.get(c, 0.0), 2), "budget": budgets.get(c, 0)}
                       for c in sorted(set(budgets) | set(spent))],
        "daily": [{"day": int(d), "spend": round(float(v), 2)} for d, v in daily.items()],
    })


@app.post("/api/transactions")
def add_transaction():
    """Add a transaction by hand. Category is optional: if you leave it out, the agent picks one."""
    body = request.get_json(force=True, silent=True)
    if not isinstance(body, dict):
        return jsonify({"error": "JSON object required"}), 400
    try:
        day = datetime.strptime(str(body.get("date", "")), "%Y-%m-%d").date().isoformat()
    except ValueError:
        return jsonify({"error": "date must look like 2026-10-29"}), 400
    ttype = body.get("type", "debit")
    if ttype not in ("debit", "credit"):
        return jsonify({"error": "type must be debit or credit"}), 400
    try:
        amount = float(body.get("amount"))
    except (TypeError, ValueError):
        return jsonify({"error": "amount must be a number"}), 400
    if not math.isfinite(amount) or amount <= 0 or amount > 10_000_000:
        return jsonify({"error": "amount must be between 0 and 1,00,00,000"}), 400
    raw_merchant = body.get("merchant")
    if not isinstance(raw_merchant, str):
        return jsonify({"error": "merchant is required (max 60 characters)"}), 400
    merchant = re.sub(r"[\x00-\x1f\x7f]+", " ", raw_merchant).strip()
    if not merchant or len(merchant) > 60:
        return jsonify({"error": "merchant is required (max 60 characters)"}), 400
    con = connection()
    raw_cat = body.get("category")
    if raw_cat is not None and raw_cat != "":
        if not isinstance(raw_cat, str) or raw_cat not in CATEGORIES:
            return jsonify({"error": "unknown category"}), 400
        category = raw_cat
    else:
        category = categorize(merchant, db.get_rules(con)) if ttype == "debit" else "Income"
    new_id = db.add_manual_transaction(con, day, ttype, round(amount, 2), merchant, category)
    return jsonify({"id": new_id, "date": day, "type": ttype, "amount": round(amount, 2),
                    "merchant": merchant, "category": category}), 201


@app.get("/api/transactions")
def transactions():
    raw_limit = request.args.get("limit", "50")
    try:
        limit = int(raw_limit)
    except ValueError:
        return jsonify({"error": "limit must be an integer"}), 400
    limit = max(1, min(limit, 500))
    rows = connection().execute(
        "SELECT id, date, type, amount, merchant, category, parser FROM transactions "
        "ORDER BY date DESC, id DESC LIMIT ?", (limit,))
    return jsonify([dict(r) for r in rows])


@app.get("/api/categories")
def categories():
    return jsonify(CATEGORIES)


@app.get("/api/rules")
def rules():
    return jsonify(db.get_rules(connection()))


@app.route("/api/transactions/<int:txn_id>/correct", methods=["POST", "OPTIONS"])
def correct(txn_id):
    if request.method == "OPTIONS":
        return "", 204
    body = request.get_json(force=True, silent=True)
    if not isinstance(body, dict):
        return jsonify({"error": "JSON object required"}), 400
    category = body.get("category")
    if not isinstance(category, str) or category not in CATEGORIES:
        return jsonify({"error": "unknown category"}), 400
    try:
        return jsonify(db.apply_correction(connection(), txn_id, category))
    except ValueError:
        return jsonify({"error": "transaction has an empty merchant"}), 400
    except KeyError:
        return jsonify({"error": "transaction not found"}), 404


if __name__ == "__main__":
    app.run(host="127.0.0.1", port=5000)         # 127.0.0.1 = only this computer can reach it
