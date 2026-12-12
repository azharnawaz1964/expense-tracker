import os
from datetime import datetime
from flask import Flask, render_template, request, redirect, url_for
from google.cloud import firestore

app = Flask(__name__)

# Initialize Firestore client
db = firestore.Client()
expenses_ref = db.collection("expenses")
budget_doc_ref = db.collection("settings").document("budget")


@app.route("/", methods=["GET"])
def index():
    # 1. Fetch current budget setting
    budget_doc = budget_doc_ref.get()
    budget = float(budget_doc.to_dict().get("amount", 0.0)) if budget_doc.exists else 0.0

    # 2. Fetch expenses ordered by newest first
    docs = expenses_ref.order_by("created_at", direction=firestore.Query.DESCENDING).stream()
    
    expenses = []
    total_spent = 0.0
    
    for doc in docs:
        item = doc.to_dict()
        item["id"] = doc.id
        expenses.append(item)
        total_spent += float(item.get("amount", 0))

    # 3. Calculate remaining budget and usage percentage
    remaining = budget - total_spent
    percent_used = min(round((total_spent / budget) * 100, 1), 100) if budget > 0 else 0
        
    return render_template(
        "index.html",
        expenses=expenses,
        total=round(total_spent, 2),
        budget=round(budget, 2),
        remaining=round(remaining, 2),
        percent_used=percent_used
    )


@app.route("/set-budget", methods=["POST"])
def set_budget():
    try:
        budget_amount = float(request.form.get("budget", 0))
    except ValueError:
        budget_amount = 0.0

    if budget_amount >= 0:
        budget_doc_ref.set({
            "amount": round(budget_amount, 2),
            "updated_at": firestore.SERVER_TIMESTAMP
        })

    return redirect(url_for("index"))


@app.route("/add", methods=["POST"])
def add_expense():
    title = request.form.get("title", "").strip()
    category = request.form.get("category", "General")
    date_str = request.form.get("date") or datetime.now().strftime("%Y-%m-%d")
    
    try:
        amount = float(request.form.get("amount", 0))
    except ValueError:
        amount = 0.0

    if title and amount > 0:
        expenses_ref.add({
            "title": title,
            "amount": round(amount, 2),
            "category": category,
            "date": date_str,
            "created_at": firestore.SERVER_TIMESTAMP
        })

    return redirect(url_for("index"))


@app.route("/delete/<expense_id>", methods=["POST"])
def delete_expense(expense_id):
    expenses_ref.document(expense_id).delete()
    return redirect(url_for("index"))


if __name__ == "__main__":
    port = int(os.environ.get("PORT", 8080))
    app.run(host="0.0.0.0", port=port)
