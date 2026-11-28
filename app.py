
from flask import (
    Flask, render_template, request, redirect,
    url_for, flash, session
)
import sqlite3
import os
import uuid
from werkzeug.utils import secure_filename
from werkzeug.security import generate_password_hash, check_password_hash

app = Flask(__name__)
app.secret_key = os.environ.get(
    "SECRET_KEY", "sharemeal-development-key"
)

app.config["MAX_CONTENT_LENGTH"] = 5 * 1024 * 1024

DATABASE = os.path.join(app.root_path, "sharemeal.db")
UPLOAD_FOLDER = os.path.join(app.root_path, "static", "uploads")
ALLOWED_EXTENSIONS = {"jpg", "jpeg", "png", "webp"}

os.makedirs(UPLOAD_FOLDER, exist_ok=True)


def get_connection():
    conn = sqlite3.connect(DATABASE)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA foreign_keys = ON")
    return conn


def allowed_file(filename):
    return (
        "." in filename
        and filename.rsplit(".", 1)[1].lower() in ALLOWED_EXTENSIONS
    )


def init_db():
    conn = get_connection()

    conn.executescript("""
        CREATE TABLE IF NOT EXISTS users (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            name TEXT NOT NULL,
            email TEXT UNIQUE NOT NULL,
            password TEXT NOT NULL,
            role TEXT NOT NULL DEFAULT 'user'
        );

        CREATE TABLE IF NOT EXISTS donations (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            user_id INTEGER,
            food_name TEXT NOT NULL,
            quantity TEXT NOT NULL,
            location TEXT NOT NULL,
            pickup_time TEXT NOT NULL,
            description TEXT,
            status TEXT NOT NULL DEFAULT 'Available',
            FOREIGN KEY (user_id) REFERENCES users(id)
        );

        CREATE TABLE IF NOT EXISTS pickup_requests (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            donation_id INTEGER NOT NULL,
            requester_id INTEGER NOT NULL,
            status TEXT NOT NULL DEFAULT 'Pending',
            FOREIGN KEY (donation_id) REFERENCES donations(id),
            FOREIGN KEY (requester_id) REFERENCES users(id)
        );
    """)

    # Add image column to existing databases without deleting data.
    donation_columns = {
        row["name"]
        for row in conn.execute("PRAGMA table_info(donations)")
    }

    if "image_filename" not in donation_columns:
        conn.execute(
            "ALTER TABLE donations ADD COLUMN image_filename TEXT"
        )

    admin = conn.execute(
        "SELECT id FROM users WHERE email = ?",
        ("admin@sharemeal.com",)
    ).fetchone()

    if not admin:
        conn.execute(
            """INSERT INTO users (name, email, password, role)
               VALUES (?, ?, ?, ?)""",
            (
                "ShareMeal Admin",
                "admin@sharemeal.com",
                generate_password_hash("Admin@123"),
                "admin"
            )
        )

    conn.commit()
    conn.close()


@app.route("/")
def home():
    conn = get_connection()
    donations = conn.execute(
        """SELECT * FROM donations
           WHERE status = 'Available'
           ORDER BY id DESC"""
    ).fetchall()
    conn.close()

    return render_template("home.html", donations=donations)


@app.route("/register", methods=["GET", "POST"])
def register():
    if request.method == "POST":
        name = request.form.get("name", "").strip()
        email = request.form.get("email", "").strip().lower()
        password = request.form.get("password", "")

        if not name or not email or len(password) < 6:
            flash("Enter all details. Password must have at least 6 characters.")
            return redirect(url_for("register"))

        conn = get_connection()
        try:
            conn.execute(
                """INSERT INTO users (name, email, password)
                   VALUES (?, ?, ?)""",
                (name, email, generate_password_hash(password))
            )
            conn.commit()
            flash("Registration successful. Please log in.")
            return redirect(url_for("login"))
        except sqlite3.IntegrityError:
            flash("This email is already registered.")
        finally:
            conn.close()

    return render_template("register.html")


@app.route("/login", methods=["GET", "POST"])
def login():
    if request.method == "POST":
        email = request.form.get("email", "").strip().lower()
        password = request.form.get("password", "")

        conn = get_connection()
        user = conn.execute(
            "SELECT * FROM users WHERE email = ?", (email,)
        ).fetchone()
        conn.close()

        if user and check_password_hash(user["password"], password):
            session.clear()
            session["user_id"] = user["id"]
            session["user_name"] = user["name"]
            session["role"] = user["role"]

            if user["role"] == "admin":
                return redirect(url_for("admin"))

            return redirect(url_for("home"))

        flash("Invalid email or password.")

    return render_template("login.html")


@app.route("/logout")
def logout():
    session.clear()
    return redirect(url_for("home"))


@app.route("/donate", methods=["GET", "POST"])
def donate():
    if "user_id" not in session:
        flash("Please log in before donating food.")
        return redirect(url_for("login"))

    if request.method == "POST":
        food_name = request.form.get("food_name", "").strip()
        quantity = request.form.get("quantity", "").strip()
        location = request.form.get("location", "").strip()
        pickup_time = request.form.get("pickup_time", "").strip()
        description = request.form.get("description", "").strip()
        image = request.files.get("food_image")

        if not all([food_name, quantity, location, pickup_time]):
            flash("Please fill in all required fields.")
            return redirect(url_for("donate"))

        if not image or image.filename == "":
            flash("Please upload a food photo.")
            return redirect(url_for("donate"))

        if not allowed_file(image.filename):
            flash("Upload JPG, JPEG, PNG or WEBP image only.")
            return redirect(url_for("donate"))

        original_name = secure_filename(image.filename)
        extension = original_name.rsplit(".", 1)[1].lower()
        image_filename = f"{uuid.uuid4().hex}.{extension}"
        image_path = os.path.join(UPLOAD_FOLDER, image_filename)

        image.save(image_path)

        conn = get_connection()
        conn.execute(
            """INSERT INTO donations
               (user_id, food_name, quantity, location,
                pickup_time, description, image_filename)
               VALUES (?, ?, ?, ?, ?, ?, ?)""",
            (
                session["user_id"], food_name, quantity,
                location, pickup_time, description, image_filename
            )
        )
        conn.commit()
        conn.close()

        flash("Your food donation has been added!")
        return redirect(url_for("home"))

    return render_template("donate.html")

@app.route("/donation/<int:donation_id>/update-photo", methods=["POST"])
def update_donation_photo(donation_id):
    if "user_id" not in session:
        flash("Please log in first.")
        return redirect(url_for("login"))

    image = request.files.get("food_image")

    if not image or image.filename == "":
        flash("Please select a photo.")
        return redirect(url_for("dashboard"))

    if not allowed_file(image.filename):
        flash("Upload JPG, JPEG, PNG or WEBP image only.")
        return redirect(url_for("dashboard"))

    conn = get_connection()

    # Check that this donation belongs to the logged-in user
    donation = conn.execute(
        "SELECT * FROM donations WHERE id = ? AND user_id = ?",
        (donation_id, session["user_id"])
    ).fetchone()

    if donation is None:
        conn.close()
        flash("Donation not found or you don't have permission.")
        return redirect(url_for("dashboard"))

    original_name = secure_filename(image.filename)
    extension = original_name.rsplit(".", 1)[1].lower()
    image_filename = f"{uuid.uuid4().hex}.{extension}"
    image_path = os.path.join(UPLOAD_FOLDER, image_filename)

    image.save(image_path)

    conn.execute(
        "UPDATE donations SET image_filename = ? WHERE id = ?",
        (image_filename, donation_id)
    )

    conn.commit()
    conn.close()

    flash("Food photo updated successfully!")
    return redirect(url_for("dashboard"))



@app.route("/request-pickup/<int:donation_id>", methods=["POST"])
def request_pickup(donation_id):
    if "user_id" not in session:
        flash("Please log in to request a pickup.")
        return redirect(url_for("login"))

    conn = get_connection()
    donation = conn.execute(
        """SELECT * FROM donations
           WHERE id = ? AND status = 'Available'""",
        (donation_id,)
    ).fetchone()

    if not donation:
        conn.close()
        flash("This donation is no longer available.")
        return redirect(url_for("home"))

    if donation["user_id"] == session["user_id"]:
        conn.close()
        flash("You cannot request your own donation.")
        return redirect(url_for("home"))

    existing = conn.execute(
        """SELECT id FROM pickup_requests
           WHERE donation_id = ? AND requester_id = ?
           AND status IN ('Pending', 'Approved')""",
        (donation_id, session["user_id"])
    ).fetchone()

    if existing:
        flash("You already have an active request for this donation.")
    else:
        conn.execute(
            """INSERT INTO pickup_requests (donation_id, requester_id)
               VALUES (?, ?)""",
            (donation_id, session["user_id"])
        )
        conn.commit()
        flash("Pickup request submitted! The donor can now review it.")

    conn.close()
    return redirect(url_for("dashboard"))


@app.route("/dashboard")
def dashboard():
    if "user_id" not in session:
        flash("Please log in to view your dashboard.")
        return redirect(url_for("login"))

    conn = get_connection()
    user_id = session["user_id"]

    my_donations = conn.execute(
        """SELECT * FROM donations
           WHERE user_id = ?
           ORDER BY id DESC""",
        (user_id,)
    ).fetchall()

    # Requests made by the logged-in user.
    my_requests = conn.execute(
        """SELECT pickup_requests.*, donations.food_name,
                  donations.quantity, donations.location,
                  donations.pickup_time, donations.status AS donation_status,
                  donors.name AS donor_name
           FROM pickup_requests
           JOIN donations ON pickup_requests.donation_id = donations.id
           LEFT JOIN users AS donors ON donations.user_id = donors.id
           WHERE pickup_requests.requester_id = ?
           ORDER BY pickup_requests.id DESC""",
        (user_id,)
    ).fetchall()

    # Requests received for the logged-in user's donations.
    received_requests = conn.execute(
        """SELECT pickup_requests.*, donations.food_name,
                  donations.quantity, donations.location,
                  donations.pickup_time,
                  donations.status AS donation_status,
                  requesters.name AS requester_name     
           FROM pickup_requests
           JOIN donations ON pickup_requests.donation_id = donations.id
           JOIN users AS requesters
                ON pickup_requests.requester_id = requesters.id
           WHERE donations.user_id = ?
           ORDER BY pickup_requests.id DESC""",
        (user_id,)
    ).fetchall()

    conn.close()

    return render_template(
        "dashboard.html",
        my_donations=my_donations,
        my_requests=my_requests,
        received_requests=received_requests
    )


@app.route("/pickup-request/<int:request_id>/<action>", methods=["POST"])
def donor_update_request(request_id, action):
    if "user_id" not in session:
        flash("Please log in.")
        return redirect(url_for("login"))

    if action not in ("approve", "reject"):
        flash("Invalid action.")
        return redirect(url_for("dashboard"))

    conn = get_connection()

    pickup = conn.execute(
        """SELECT pickup_requests.*, donations.user_id AS donor_id,
                  donations.status AS donation_status
           FROM pickup_requests
           JOIN donations
             ON pickup_requests.donation_id = donations.id
           WHERE pickup_requests.id = ?""",
        (request_id,)
    ).fetchone()

    is_admin = session.get("role") == "admin"
    is_donor = pickup and pickup["donor_id"] == session["user_id"]

    if not pickup or not (is_donor or is_admin):
        conn.close()
        flash("You are not allowed to manage this request.")
        return redirect(url_for("dashboard"))

    if pickup["status"] != "Pending":
        conn.close()
        flash("This request has already been processed.")
        return redirect(url_for("dashboard"))

    if pickup["donation_status"] != "Available":
        conn.close()
        flash("This donation is no longer available.")
        return redirect(url_for("dashboard"))

    if action == "approve":
        conn.execute(
            """UPDATE pickup_requests SET status = 'Approved'
               WHERE id = ?""",
            (request_id,)
        )

        # Reject other pending requests for this same donation.
        conn.execute(
            """UPDATE pickup_requests SET status = 'Rejected'
               WHERE donation_id = ? AND id != ?
               AND status = 'Pending'""",
            (pickup["donation_id"], request_id)
        )

        conn.execute(
            """UPDATE donations SET status = 'Reserved'
               WHERE id = ?""",
            (pickup["donation_id"],)
        )

        flash("Pickup request approved. The food is reserved.")
    else:
        conn.execute(
            """UPDATE pickup_requests SET status = 'Rejected'
               WHERE id = ?""",
            (request_id,)
        )
        flash("Pickup request rejected.")

    conn.commit()
    conn.close()
    return redirect(url_for("dashboard"))


@app.route("/confirm-collection/<int:request_id>", methods=["POST"])
def confirm_collection(request_id):
    if "user_id" not in session:
        flash("Please log in.")
        return redirect(url_for("login"))

    conn = get_connection()

    pickup = conn.execute(
        """SELECT pickup_requests.*, donations.status AS donation_status
           FROM pickup_requests
           JOIN donations
             ON pickup_requests.donation_id = donations.id
           WHERE pickup_requests.id = ?""",
        (request_id,)
    ).fetchone()

    if not pickup or pickup["requester_id"] != session["user_id"]:
        conn.close()
        flash("You are not allowed to confirm this collection.")
        return redirect(url_for("dashboard"))

    if pickup["status"] != "Approved":
        conn.close()
        flash("Only an approved pickup can be confirmed.")
        return redirect(url_for("dashboard"))

    conn.execute(
        """UPDATE pickup_requests SET status = 'Collected'
           WHERE id = ?""",
        (request_id,)
    )

    conn.execute(
        """UPDATE donations SET status = 'Collected'
           WHERE id = ?""",
        (pickup["donation_id"],)
    )

    conn.commit()
    conn.close()

    flash("Collection confirmed! Thank you for sharing food.")
    return redirect(url_for("dashboard"))


@app.route("/admin")
def admin():
    if session.get("role") != "admin":
        flash("Please log in as an administrator.")
        return redirect(url_for("login"))

    conn = get_connection()

    users = conn.execute(
        "SELECT id, name, email, role FROM users ORDER BY id DESC"
    ).fetchall()

    donations = conn.execute(
        """SELECT donations.*, users.name AS donor_name
           FROM donations
           LEFT JOIN users ON donations.user_id = users.id
           ORDER BY donations.id DESC"""
    ).fetchall()

    requests = conn.execute(
        """SELECT pickup_requests.*, donations.food_name,
                  users.name AS requester_name
           FROM pickup_requests
           JOIN donations ON pickup_requests.donation_id = donations.id
           JOIN users ON pickup_requests.requester_id = users.id
           ORDER BY pickup_requests.id DESC"""
    ).fetchall()

    stats = {
        "users": conn.execute(
            "SELECT COUNT(*) FROM users"
        ).fetchone()[0],
        "donations": conn.execute(
            "SELECT COUNT(*) FROM donations"
        ).fetchone()[0],
        "requests": conn.execute(
            "SELECT COUNT(*) FROM pickup_requests"
        ).fetchone()[0],
        "available": conn.execute(
            """SELECT COUNT(*) FROM donations
               WHERE status = 'Available'"""
        ).fetchone()[0]
    }

    conn.close()

    return render_template(
        "admin.html",
        users=users,
        donations=donations,
        requests=requests,
        stats=stats
    )


@app.route("/admin/request/<int:request_id>/<action>", methods=["POST"])
def admin_update_request(request_id, action):
    if session.get("role") != "admin":
        flash("Administrator access required.")
        return redirect(url_for("login"))

    # Admin uses the same approval/rejection logic.
    return donor_update_request(request_id, action)


if __name__ == "__main__":
    init_db()
    app.run(debug=True)
