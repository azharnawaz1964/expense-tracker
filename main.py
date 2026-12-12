import io
import os
import uuid
from datetime import datetime
from flask import Flask, render_template, request, redirect, url_for, send_file, abort
from google.cloud import firestore, storage
from werkzeug.utils import secure_filename

app = Flask(__name__)
app.config["MAX_CONTENT_LENGTH"] = 5 * 1024 * 1024  # 5 MB max upload size

# Initialize Firestore and Cloud Storage clients
db = firestore.Client()
expenses_ref = db.collection("expenses")
budget_doc_ref = db.collection("settings").document("budget")

storage_client = storage.Client()
BUCKET_NAME = os.environ.get("RECEIPT_BUCKET_NAME")
ALLOWED_EXTENSIONS = {"png", "jpg", "jpeg", "webp", "pdf"}


def allowed_file(filename):
    return "." in filename and filename.rsplit(".", 1)[1].lower() in ALLOWED_EXTENSIONS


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
        percent_used=percent_used,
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
            "updated_at": firestore.SERVER_TIMESTAMP,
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
        expense_data = {
            "title": title,
            "amount": round(amount, 2),
            "category": category,
            "date": date_str,
            "created_at": firestore.SERVER_TIMESTAMP,
        }

        # Handle optional receipt upload to Cloud Storage
        receipt_file = request.files.get("receipt")
        if receipt_file and receipt_file.filename and allowed_file(receipt_file.filename) and BUCKET_NAME:
            safe_name = secure_filename(receipt_file.filename)
            blob_name = f"receipts/{uuid.uuid4().hex}_{safe_name}"

            bucket = storage_client.bucket(BUCKET_NAME)
            blob = bucket.blob(blob_name)
            blob.upload_from_file(
                receipt_file.stream,
                content_type=receipt_file.mimetype,
            )

            expense_data["receipt_blob"] = blob_name
            expense_data["receipt_filename"] = safe_name
            expense_data["receipt_content_type"] = receipt_file.mimetype

        expenses_ref.add(expense_data)

    return redirect(url_for("index"))


@app.route("/receipt/<expense_id>", methods=["GET"])
def view_receipt(expense_id):
    if not BUCKET_NAME:
        abort(404)

    doc = expenses_ref.document(expense_id).get()
    if not doc.exists:
        abort(404)

    item = doc.to_dict()
    blob_name = item.get("receipt_blob")
    if not blob_name:
        abort(404)

    bucket = storage_client.bucket(BUCKET_NAME)
    blob = bucket.blob(blob_name)
    if not blob.exists():
        abort(404)

    file_bytes = blob.download_as_bytes()
    content_type = item.get("receipt_content_type") or blob.content_type or "application/octet-stream"
    filename = item.get("receipt_filename", "receipt")

    return send_file(
        io.BytesIO(file_bytes),
        mimetype=content_type,
        download_name=filename,
        as_attachment=False,
    )


@app.route("/delete/<expense_id>", methods=["POST"])
def delete_expense(expense_id):
    doc_ref = expenses_ref.document(expense_id)
    doc = doc_ref.get()

    if doc.exists:
        blob_name = doc.to_dict().get("receipt_blob")
        if blob_name and BUCKET_NAME:
            try:
                bucket = storage_client.bucket(BUCKET_NAME)
                blob = bucket.blob(blob_name)
                if blob.exists():
                    blob.delete()
            except Exception:
                pass

        doc_ref.delete()

    return redirect(url_for("index"))


if __name__ == "__main__":
    port = int(os.environ.get("PORT", 8080))
    app.run(host="0.0.0.0", port=port)