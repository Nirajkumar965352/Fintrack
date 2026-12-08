
import json
import os
import uuid
import secrets

from urllib.request import Request, urlopen
from urllib.error import HTTPError, URLError

from flask_socketio import SocketIO, emit, join_room
from flask import Flask, render_template, redirect, url_for, request, flash, abort, session
from datetime import date, datetime, timedelta
from flask_sqlalchemy import SQLAlchemy
from dotenv import load_dotenv

from flask_login import (
    LoginManager, UserMixin, login_user, logout_user,
    login_required, current_user
)

from werkzeug.utils import secure_filename
from werkzeug.security import generate_password_hash, check_password_hash
from sqlalchemy import inspect, func, or_

load_dotenv()

from config import Config

app = Flask(__name__)
app.config.from_object(Config)

socketio = SocketIO(app, cors_allowed_origins=None)

db = SQLAlchemy(app)


# --------------------------------------------------
# LOGIN MANAGER
# --------------------------------------------------

login_manager = LoginManager()
login_manager.init_app(app)
login_manager.login_view = "login"
login_manager.login_message = "Please login first."


# --------------------------------------------------
# DATABASE MODELS
# --------------------------------------------------

class User(UserMixin, db.Model):
    id = db.Column(db.Integer, primary_key=True)
    username = db.Column(db.String(100), nullable=False)
    email = db.Column(db.String(150), unique=True, nullable=False)
    password = db.Column(db.String(255), nullable=False)

    is_admin = db.Column(db.Boolean, default=False, nullable=False)
    is_blocked = db.Column(db.Boolean, default=False, nullable=False)
    last_seen = db.Column(db.DateTime, nullable=True)
    phone = db.Column(db.String(15), nullable=True)
    profile_photo = db.Column(db.String(255), nullable=True)
    created_at = db.Column(
        db.DateTime,
        nullable=True,
        default=datetime.utcnow
    )


class Transaction(db.Model):
    id = db.Column(db.Integer, primary_key=True)
    user_id = db.Column(db.Integer, db.ForeignKey("user.id"), nullable=False)
    transaction_type = db.Column(db.String(20), nullable=False)
    category = db.Column(db.String(100), nullable=False)
    amount = db.Column(db.Float, nullable=False)
    transaction_date = db.Column(db.Date, nullable=False, default=date.today)
    description = db.Column(db.String(250))

    user = db.relationship("User", backref="transactions")


class Budget(db.Model):
    id = db.Column(db.Integer, primary_key=True)
    user_id = db.Column(db.Integer, db.ForeignKey("user.id"), nullable=False)
    category = db.Column(db.String(100), nullable=False)
    monthly_limit = db.Column(db.Float, nullable=False)
    month = db.Column(db.Integer, nullable=False)
    year = db.Column(db.Integer, nullable=False)

    user = db.relationship("User", backref="budgets")


class PendingRegistration(db.Model):
    id = db.Column(db.Integer, primary_key=True)
    username = db.Column(db.String(100), nullable=False)
    email = db.Column(db.String(150), nullable=False)
    phone = db.Column(db.String(15), nullable=False)
    password = db.Column(db.String(255), nullable=False)
    otp_hash = db.Column(db.String(255), nullable=False)
    expires_at = db.Column(db.DateTime, nullable=False)
    attempts = db.Column(db.Integer, default=0)
    profile_photo = db.Column(db.String(255), nullable=True)
    created_at = db.Column(db.DateTime, default=datetime.utcnow)


class PasswordResetOTP(db.Model):
    id = db.Column(db.Integer, primary_key=True)
    user_id = db.Column(db.Integer, db.ForeignKey("user.id"), nullable=False)
    otp_hash = db.Column(db.String(255), nullable=False)
    expires_at = db.Column(db.DateTime, nullable=False)
    attempts = db.Column(db.Integer, default=0)
    created_at = db.Column(db.DateTime, default=datetime.utcnow)


# --------------------------------------------------
# LIVE CHAT MODELS
# --------------------------------------------------

class SupportChat(db.Model):
    id = db.Column(db.Integer, primary_key=True)
    user_id = db.Column(
        db.Integer,
        db.ForeignKey("user.id"),
        nullable=False,
        unique=True
    )
    created_at = db.Column(db.DateTime, default=datetime.utcnow)
    updated_at = db.Column(db.DateTime, default=datetime.utcnow)
    deleted_by_user = db.Column(db.Boolean, default=False, nullable=False)
    deleted_at = db.Column(db.DateTime, nullable=True)

    user = db.relationship("User", backref="support_chat")


class ChatMessage(db.Model):
    id = db.Column(db.Integer, primary_key=True)
    chat_id = db.Column(
        db.Integer,
        db.ForeignKey("support_chat.id"),
        nullable=False
    )
    sender_id = db.Column(
        db.Integer,
        db.ForeignKey("user.id"),
        nullable=False
    )
    message = db.Column(db.Text, nullable=False)
    created_at = db.Column(db.DateTime, default=datetime.utcnow)
    is_read = db.Column(db.Boolean, default=False, nullable=False)

    chat = db.relationship(
        "SupportChat",
        backref=db.backref(
            "messages",
            lazy=True,
            order_by="ChatMessage.created_at"
        )
    )
    sender = db.relationship("User", foreign_keys=[sender_id])


# --------------------------------------------------
# BREVO EMAIL FUNCTION
# --------------------------------------------------

def send_brevo_email(to_email, subject, message):

    api_key = os.getenv("BREVO_API_KEY")

    if not api_key:
        raise Exception("BREVO_API_KEY is not configured.")

    url = "https://api.brevo.com/v3/smtp/email"

    payload = {
        "sender": {
            "name": "FinTrack",
            "email": "nirajkumar965352@gmail.com"
        },
        "to": [
            {
                "email": to_email
            }
        ],
        "subject": subject,
        "textContent": message
    }

    headers = {
        "accept": "application/json",
        "api-key": api_key,
        "content-type": "application/json"
    }

    data = json.dumps(payload).encode("utf-8")

    req = Request(
        url,
        data=data,
        headers=headers,
        method="POST"
    )

    try:
        with urlopen(req, timeout=20) as response:
            print("BREVO EMAIL STATUS:", response.status)
            return True

    except HTTPError as e:
        error = e.read().decode("utf-8", errors="replace")
        print("BREVO API ERROR:", error)
        raise Exception("Brevo rejected the email request.")

    except URLError as e:
        print("BREVO CONNECTION ERROR:", str(e))
        raise Exception("Could not connect to Brevo.")


# --------------------------------------------------
# REGISTRATION OTP
# --------------------------------------------------

def send_registration_otp(pending):

    otp = str(secrets.randbelow(900000) + 100000)

    pending.otp_hash = generate_password_hash(otp)
    pending.expires_at = datetime.utcnow() + timedelta(minutes=5)
    pending.attempts = 0

    db.session.commit()

    message = f"""
Hello {pending.username},

Your FinTrack registration OTP is: {otp}

This OTP is valid for 5 minutes.

Please do not share this OTP with anyone.

Thank you,
FinTrack Team
"""

    send_brevo_email(
        to_email=pending.email,
        subject="FinTrack Registration OTP",
        message=message
    )


# --------------------------------------------------
# PASSWORD RESET OTP
# --------------------------------------------------

def send_password_reset_otp(user):

    otp = str(secrets.randbelow(900000) + 100000)

    reset_record = PasswordResetOTP.query.filter_by(
        user_id=user.id
    ).first()

    if reset_record:
        reset_record.otp_hash = generate_password_hash(otp)
        reset_record.expires_at = datetime.utcnow() + timedelta(minutes=5)
        reset_record.attempts = 0
        reset_record.created_at = datetime.utcnow()

    else:
        reset_record = PasswordResetOTP(
            user_id=user.id,
            otp_hash=generate_password_hash(otp),
            expires_at=datetime.utcnow() + timedelta(minutes=5),
            attempts=0
        )
        db.session.add(reset_record)

    db.session.commit()

    message = f"""
Hello {user.username},

Your FinTrack password reset OTP is: {otp}

This OTP is valid for 5 minutes.

Please do not share this OTP with anyone.

Thank you,
FinTrack Team
"""

    send_brevo_email(
        to_email=user.email,
        subject="FinTrack Password Reset OTP",
        message=message
    )

# --------------------------------------------------
# DATABASE MIGRATION
# Existing data will be preserved.
# --------------------------------------------------

def migrate_user_table():
    inspector = inspect(db.engine)

    if "user" not in inspector.get_table_names():
        return

    columns = [
        column["name"]
        for column in inspector.get_columns("user")
    ]

    with db.engine.begin() as connection:

        if "is_admin" not in columns:
            connection.exec_driver_sql(
                "ALTER TABLE user ADD COLUMN "
                "is_admin BOOLEAN NOT NULL DEFAULT 0"
            )

        if "last_seen" not in columns:
            connection.exec_driver_sql(
                "ALTER TABLE user ADD COLUMN last_seen DATETIME"
            )

        if "is_blocked" not in columns:
            connection.exec_driver_sql(
                "ALTER TABLE user ADD COLUMN "
                "is_blocked BOOLEAN NOT NULL DEFAULT 0"
            )

        if "phone" not in columns:
            connection.exec_driver_sql(
                "ALTER TABLE user ADD COLUMN phone VARCHAR(15)"
            )

        if "profile_photo" not in columns:
            connection.exec_driver_sql(
                "ALTER TABLE user ADD COLUMN profile_photo VARCHAR(255)"
            )

        if "created_at" not in columns:
            connection.exec_driver_sql(
                "ALTER TABLE user ADD COLUMN created_at DATETIME"
            )


with app.app_context():
    db.create_all()
    migrate_user_table()


# --------------------------------------------------
# USER LOADER
# --------------------------------------------------

@login_manager.user_loader
def load_user(user_id):
    return db.session.get(User, int(user_id))


# --------------------------------------------------
# ADMIN SECURITY HELPER
# --------------------------------------------------

def admin_required():
    if not current_user.is_authenticated:
        return redirect(url_for("login"))

    if not current_user.is_admin:
        abort(403)

    return None


def get_managed_user(user_id):
    user = db.session.get(User, user_id)

    if user is None:
        abort(404)

    if user.is_admin:
        abort(403)

    return user


# --------------------------------------------------
# TRACK USER ACTIVITY AND BLOCKED SESSIONS
# --------------------------------------------------

@app.before_request
def update_last_active():

    if current_user.is_authenticated:

        if current_user.is_blocked:
            logout_user()
            flash(
                "Your account has been blocked. Contact the administrator.",
                "danger"
            )

            if request.endpoint != "login":
                return redirect(url_for("login"))

        current_user.last_seen = datetime.utcnow()
        db.session.commit()


# --------------------------------------------------
# FINTRACK LIVE SUPPORT CHAT
# --------------------------------------------------

def get_or_create_support_chat(user_id):
    chat = SupportChat.query.filter_by(user_id=user_id).first()

    if not chat:
        chat = SupportChat(user_id=user_id)
        db.session.add(chat)
        db.session.commit()

    return chat


@app.route("/support-chat")
@login_required
def support_chat():

    if current_user.is_admin:
        return redirect(url_for("admin_support_chats"))

    chat = get_or_create_support_chat(current_user.id)

    return render_template(
        "support_chat.html",
        chat=chat
    )


@app.route("/support-chat/hide", methods=["POST"])
@login_required
def hide_support_chat():

    if current_user.is_admin:
        abort(403)

    chat = SupportChat.query.filter_by(
        user_id=current_user.id
    ).first_or_404()

    chat.deleted_by_user = True
    chat.deleted_at = datetime.utcnow()

    db.session.commit()

    flash("Your chat has been hidden successfully.", "success")

    return redirect(url_for("support_chat"))


@app.route("/support-chat/reopen", methods=["POST"])
@login_required
def reopen_support_chat():

    if current_user.is_admin:
        abort(403)

    chat = SupportChat.query.filter_by(
        user_id=current_user.id
    ).first_or_404()

    chat.deleted_by_user = False
    chat.deleted_at = None

    db.session.commit()

    flash("Your chat has been reopened successfully.", "success")

    return redirect(url_for("support_chat"))


@app.route("/admin/support-chats")
@login_required
def admin_support_chats():

    if not current_user.is_admin:
        abort(403)

    chats = SupportChat.query.order_by(
        SupportChat.updated_at.desc()
    ).all()

    return render_template(
        "admin_support_chats.html",
        chats=chats
    )


@app.route("/admin/support-chat/<int:user_id>")
@login_required
def admin_support_chat(user_id):

    if not current_user.is_admin:
        abort(403)

    chat = SupportChat.query.filter_by(
        user_id=user_id
    ).first_or_404()

    return render_template(
        "admin_support_chat.html",
        chat=chat
    )


# --------------------------------------------------
# SOCKET CONNECTION SECURITY
# --------------------------------------------------

@socketio.on("connect")
def handle_chat_connect():

    if not current_user.is_authenticated:
        return False

    if current_user.is_blocked:
        return False


# --------------------------------------------------
# JOIN CHAT ROOM
# --------------------------------------------------

@socketio.on("join_chat")
def handle_join_chat(data):

    if not current_user.is_authenticated:
        return

    try:
        chat_id = int(data.get("chat_id"))
    except (TypeError, ValueError, AttributeError):
        return

    chat = db.session.get(SupportChat, chat_id)

    if not chat:
        return

    if not current_user.is_admin and chat.user_id != current_user.id:
        return

    room = f"chat_{chat.id}"
    join_room(room)

    ChatMessage.query.filter(
        ChatMessage.chat_id == chat.id,
        ChatMessage.sender_id != current_user.id,
        ChatMessage.is_read.is_(False)
    ).update(
        {"is_read": True},
        synchronize_session=False
    )

    db.session.commit()

    emit(
        "chat_joined",
        {"chat_id": chat.id}
    )


# --------------------------------------------------
# SEND CHAT MESSAGE
# --------------------------------------------------

@socketio.on("send_message")
def handle_send_message(data):

    if not current_user.is_authenticated:
        return

    try:
        chat_id = int(data.get("chat_id"))
        message_text = str(data.get("message", "")).strip()
    except (TypeError, ValueError, AttributeError):
        return

    if not message_text or len(message_text) > 2000:
        return

    chat = db.session.get(SupportChat, chat_id)

    if not chat:
        return

    if not current_user.is_admin and chat.user_id != current_user.id:
        return

    new_message = ChatMessage(
        chat_id=chat.id,
        sender_id=current_user.id,
        message=message_text,
        is_read=False
    )

    chat.updated_at = datetime.utcnow()

    if not current_user.is_admin:
        chat.deleted_by_user = False
        chat.deleted_at = None

    db.session.add(new_message)
    db.session.commit()

    emit(
        "new_message",
        {
            "id": new_message.id,
            "chat_id": chat.id,
            "sender_id": current_user.id,
            "sender_name": current_user.username,
            "message": new_message.message,
            "created_at": new_message.created_at.strftime(
                "%d-%m-%Y %I:%M %p"
            )
        },
        room=f"chat_{chat.id}"
    )


# --------------------------------------------------
# HOME
# --------------------------------------------------

@app.route("/")
def home():
    return render_template("index.html")


# --------------------------------------------------
# REGISTRATION
# --------------------------------------------------

@app.route("/register", methods=["GET", "POST"])
def register():

    if current_user.is_authenticated:
        if current_user.is_admin:
            return redirect(url_for("admin_dashboard"))
        return redirect(url_for("dashboard"))

    if request.method == "POST":

        username = request.form.get("username", "").strip()
        email = request.form.get("email", "").strip().lower()
        phone = request.form.get("phone", "").strip()
        password = request.form.get("password", "")
        confirm_password = request.form.get("confirm_password", "")
        profile_photo = request.files.get("profile_photo")

        if not username or not email or not phone or not password or not confirm_password:
            flash("Please fill all required fields.", "danger")

        elif not phone.isdigit() or len(phone) != 10:
            flash("Please enter a valid 10-digit mobile number.", "danger")

        elif len(password) < 6:
            flash("Password must be at least 6 characters.", "danger")

        elif password != confirm_password:
            flash("Passwords do not match.", "danger")

        elif User.query.filter_by(email=email).first():
            flash("Email already registered.", "danger")

        elif User.query.filter_by(phone=phone).first():
            flash("Mobile number already registered.", "danger")

        else:
            photo_path = None

            if profile_photo and profile_photo.filename:

                allowed_extensions = {".jpg", ".jpeg", ".png", ".webp"}

                extension = os.path.splitext(
                    secure_filename(profile_photo.filename)
                )[1].lower()

                profile_photo.seek(0, os.SEEK_END)
                file_size = profile_photo.tell()
                profile_photo.seek(0)

                if extension not in allowed_extensions:
                    flash(
                        "Only JPG, JPEG, PNG and WEBP photos are allowed.",
                        "danger"
                    )
                    return render_template("register.html")

                if file_size > 2 * 1024 * 1024:
                    flash(
                        "Profile photo must be smaller than 2 MB.",
                        "danger"
                    )
                    return render_template("register.html")

                upload_folder = os.path.join(
                    app.static_folder,
                    "uploads",
                    "profile_photos"
                )

                os.makedirs(upload_folder, exist_ok=True)

                unique_filename = uuid.uuid4().hex + extension

                profile_photo.save(
                    os.path.join(upload_folder, unique_filename)
                )

                photo_path = "uploads/profile_photos/" + unique_filename

            try:
                PendingRegistration.query.filter_by(email=email).delete()

                pending = PendingRegistration(
                    username=username,
                    email=email,
                    phone=phone,
                    password=generate_password_hash(password),
                    otp_hash="",
                    expires_at=datetime.utcnow(),
                    profile_photo=photo_path
                )

                db.session.add(pending)
                db.session.commit()

                session["pending_registration_id"] = pending.id

                send_registration_otp(pending)

                flash(
                    "OTP sent to your email. Please verify it.",
                    "success"
                )
                return redirect(url_for("verify_registration_otp"))

            except Exception as e:
                db.session.rollback()
                print("REGISTRATION OTP ERROR:", str(e))
                flash(
                    "OTP could not be sent. Please try again.",
                    "danger"
                )

    return render_template("register.html")


# --------------------------------------------------
# VERIFY REGISTRATION OTP
# --------------------------------------------------

@app.route("/verify-registration-otp", methods=["GET", "POST"])
def verify_registration_otp():

    pending_id = session.get("pending_registration_id")

    if not pending_id:
        flash("Please register first.", "danger")
        return redirect(url_for("register"))

    pending = db.session.get(PendingRegistration, pending_id)

    if not pending:
        session.pop("pending_registration_id", None)
        flash(
            "Registration session not found. Please register again.",
            "danger"
        )
        return redirect(url_for("register"))

    if datetime.utcnow() > pending.expires_at:
        db.session.delete(pending)
        db.session.commit()
        session.pop("pending_registration_id", None)
        flash("OTP has expired. Please register again.", "danger")
        return redirect(url_for("register"))

    if request.method == "POST":

        otp = request.form.get("otp", "").strip()

        if not otp.isdigit() or len(otp) != 6:
            flash("Please enter a valid 6-digit OTP.", "danger")

        elif pending.attempts >= 5:
            db.session.delete(pending)
            db.session.commit()
            session.pop("pending_registration_id", None)
            flash(
                "Too many incorrect attempts. Please register again.",
                "danger"
            )
            return redirect(url_for("register"))

        else:
            pending.attempts += 1

            if check_password_hash(pending.otp_hash, otp):

                if User.query.filter_by(email=pending.email).first():
                    db.session.delete(pending)
                    db.session.commit()
                    session.pop("pending_registration_id", None)
                    flash("Email is already registered.", "danger")
                    return redirect(url_for("login"))

                if User.query.filter_by(phone=pending.phone).first():
                    db.session.delete(pending)
                    db.session.commit()
                    session.pop("pending_registration_id", None)
                    flash("Mobile number is already registered.", "danger")
                    return redirect(url_for("register"))

                new_user = User(
                    username=pending.username,
                    email=pending.email,
                    phone=pending.phone,
                    password=pending.password,
                    profile_photo=pending.profile_photo
                )

                db.session.add(new_user)
                db.session.delete(pending)
                db.session.commit()

                session.pop("pending_registration_id", None)

                flash(
                    "Registration successful! Please login.",
                    "success"
                )
                return redirect(url_for("login"))

            else:
                db.session.commit()
                flash("Incorrect OTP. Please try again.", "danger")

    return render_template("verify_registration_otp.html")


# --------------------------------------------------
# RESEND REGISTRATION OTP
# --------------------------------------------------

@app.route("/resend-registration-otp", methods=["POST"])
def resend_registration_otp():

    pending_id = session.get("pending_registration_id")

    if not pending_id:
        flash("Please register first.", "danger")
        return redirect(url_for("register"))

    pending = db.session.get(PendingRegistration, pending_id)

    if not pending:
        session.pop("pending_registration_id", None)
        flash("Registration session not found.", "danger")
        return redirect(url_for("register"))

    now = datetime.utcnow()

    if (now - pending.created_at).total_seconds() < 60:
        flash(
            "Please wait 60 seconds before requesting another OTP.",
            "warning"
        )
        return redirect(url_for("verify_registration_otp"))

    try:
        pending.created_at = now
        send_registration_otp(pending)

        flash(
            "A new OTP has been sent to your email.",
            "success"
        )

    except Exception as e:
        db.session.rollback()
        print("RESEND REGISTRATION OTP ERROR:", str(e))
        flash("Could not resend OTP. Please try again.", "danger")

    return redirect(url_for("verify_registration_otp"))


# --------------------------------------------------
# TEST EMAIL USING BREVO
# --------------------------------------------------

@app.route("/test-email")
@login_required
def test_email():

    try:
        message = """
Hello!

Your FinTrack Brevo email service is working successfully.

Thank you,
FinTrack Team
"""

        send_brevo_email(
            to_email=current_user.email,
            subject="FinTrack Email Test",
            message=message
        )

        flash("Test email sent successfully!", "success")

    except Exception as e:
        print("BREVO TEST EMAIL ERROR:", str(e))
        flash("Email sending failed. Please check server logs.", "danger")

    if current_user.is_admin:
        return redirect(url_for("admin_dashboard"))

    return redirect(url_for("dashboard"))


# --------------------------------------------------
# LOGIN
# --------------------------------------------------

@app.route("/login", methods=["GET", "POST"])
def login():

    if current_user.is_authenticated:
        if current_user.is_admin:
            return redirect(url_for("admin_dashboard"))
        return redirect(url_for("dashboard"))

    if request.method == "POST":

        email = request.form.get("email", "").strip().lower()
        password = request.form.get("password", "")

        if not email or not password:
            flash("Please enter email and password.", "danger")
            return render_template("login.html")

        user = User.query.filter_by(email=email).first()

        if user and check_password_hash(user.password, password):

            if user.is_blocked:
                flash(
                    "Your account is blocked. Contact the administrator.",
                    "danger"
                )
                return redirect(url_for("login"))

            login_user(user)

            user.last_seen = datetime.utcnow()
            db.session.commit()

            flash("Welcome back!", "success")

            if user.is_admin:
                return redirect(url_for("admin_dashboard"))

            return redirect(url_for("dashboard"))

        flash("Invalid email or password.", "danger")

    return render_template("login.html")


# --------------------------------------------------
# FORGOT PASSWORD
# --------------------------------------------------

@app.route("/forgot-password", methods=["GET", "POST"])
def forgot_password():

    if request.method == "POST":

        email = request.form.get("email", "").strip().lower()

        if not email:
            flash("Please enter your registered email.", "danger")
            return render_template("forgot_password.html")

        user = User.query.filter_by(email=email).first()

        if not user:
            flash(
                "No account found with this email address.",
                "danger"
            )
            return render_template("forgot_password.html")

        try:
            send_password_reset_otp(user)

            session["password_reset_user_id"] = user.id

            flash(
                "Password reset OTP sent to your email.",
                "success"
            )
            return redirect(url_for("verify_password_reset_otp"))

        except Exception as e:
            db.session.rollback()
            print("PASSWORD RESET OTP ERROR:", str(e))
            flash(
                "OTP could not be sent. Please try again.",
                "danger"
            )

    return render_template("forgot_password.html")


# --------------------------------------------------
# VERIFY PASSWORD RESET OTP
# --------------------------------------------------

@app.route("/verify-password-reset-otp", methods=["GET", "POST"])
def verify_password_reset_otp():

    user_id = session.get("password_reset_user_id")

    if not user_id:
        flash(
            "Please request a password reset OTP first.",
            "danger"
        )
        return redirect(url_for("forgot_password"))

    user = db.session.get(User, user_id)

    reset_record = PasswordResetOTP.query.filter_by(
        user_id=user_id
    ).first()

    if not user or not reset_record:
        session.pop("password_reset_user_id", None)
        flash(
            "Password reset session not found. Please try again.",
            "danger"
        )
        return redirect(url_for("forgot_password"))

    if datetime.utcnow() > reset_record.expires_at:
        db.session.delete(reset_record)
        db.session.commit()
        session.pop("password_reset_user_id", None)
        flash(
            "OTP has expired. Please request a new OTP.",
            "danger"
        )
        return redirect(url_for("forgot_password"))

    if request.method == "POST":

        otp = request.form.get("otp", "").strip()

        if not otp.isdigit() or len(otp) != 6:
            flash("Please enter a valid 6-digit OTP.", "danger")

        elif reset_record.attempts >= 5:
            db.session.delete(reset_record)
            db.session.commit()
            session.pop("password_reset_user_id", None)
            flash(
                "Too many incorrect attempts. Please request a new OTP.",
                "danger"
            )
            return redirect(url_for("forgot_password"))

        else:
            reset_record.attempts += 1

            if check_password_hash(reset_record.otp_hash, otp):
                db.session.commit()

                session["password_reset_verified"] = True

                return redirect(url_for("reset_password"))

            else:
                db.session.commit()
                flash("Incorrect OTP. Please try again.", "danger")

    return render_template("verify_password_reset_otp.html")


# --------------------------------------------------
# RESEND PASSWORD RESET OTP
# --------------------------------------------------

@app.route("/resend-password-reset-otp", methods=["POST"])
def resend_password_reset_otp():

    user_id = session.get("password_reset_user_id")

    if not user_id:
        flash(
            "Please request a password reset OTP first.",
            "danger"
        )
        return redirect(url_for("forgot_password"))

    user = db.session.get(User, user_id)

    if not user:
        session.pop("password_reset_user_id", None)
        flash("User not found.", "danger")
        return redirect(url_for("forgot_password"))

    reset_record = PasswordResetOTP.query.filter_by(
        user_id=user_id
    ).first()

    if not reset_record:
        flash("Please request a new OTP.", "danger")
        return redirect(url_for("forgot_password"))

    now = datetime.utcnow()

    if (now - reset_record.created_at).total_seconds() < 60:
        flash(
            "Please wait 60 seconds before requesting another OTP.",
            "warning"
        )
        return redirect(url_for("verify_password_reset_otp"))

    try:
        reset_record.created_at = now
        session.pop("password_reset_verified", None)

        send_password_reset_otp(user)

        flash(
            "A new password reset OTP has been sent.",
            "success"
        )

    except Exception as e:
        db.session.rollback()
        print("RESEND PASSWORD OTP ERROR:", str(e))
        flash(
            "Could not resend OTP. Please try again.",
            "danger"
        )

    return redirect(url_for("verify_password_reset_otp"))


# --------------------------------------------------
# RESET PASSWORD
# --------------------------------------------------

@app.route("/reset-password", methods=["GET", "POST"])
def reset_password():

    user_id = session.get("password_reset_user_id")

    if not user_id or not session.get("password_reset_verified"):
        flash("Please verify your OTP first.", "danger")
        return redirect(url_for("forgot_password"))

    user = db.session.get(User, user_id)

    reset_record = PasswordResetOTP.query.filter_by(
        user_id=user_id
    ).first()

    if not user or not reset_record:
        session.pop("password_reset_user_id", None)
        session.pop("password_reset_verified", None)
        flash(
            "Password reset session not found. Please try again.",
            "danger"
        )
        return redirect(url_for("forgot_password"))

    if datetime.utcnow() > reset_record.expires_at:
        db.session.delete(reset_record)
        db.session.commit()
        session.pop("password_reset_user_id", None)
        session.pop("password_reset_verified", None)
        flash(
            "OTP has expired. Please request a new OTP.",
            "danger"
        )
        return redirect(url_for("forgot_password"))

    if request.method == "POST":

        password = request.form.get("password", "")
        confirm_password = request.form.get("confirm_password", "")

        if not password or not confirm_password:
            flash("Please fill both password fields.", "danger")

        elif len(password) < 6:
            flash("Password must be at least 6 characters.", "danger")

        elif password != confirm_password:
            flash("Passwords do not match.", "danger")

        else:
            user.password = generate_password_hash(password)

            db.session.delete(reset_record)
            db.session.commit()

            session.pop("password_reset_user_id", None)
            session.pop("password_reset_verified", None)

            flash(
                "Password changed successfully. Please login.",
                "success"
            )
            return redirect(url_for("login"))

    return render_template("reset_password.html")

# --------------------------------------------------
# USER DASHBOARD
# --------------------------------------------------

@app.route("/dashboard")
@login_required
def dashboard():

    if current_user.is_admin:
        return redirect(url_for("admin_dashboard"))

    transactions = Transaction.query.filter_by(
        user_id=current_user.id
    ).order_by(Transaction.transaction_date.desc()).all()

    budgets = Budget.query.filter_by(
        user_id=current_user.id
    ).all()

    income = sum(
        t.amount for t in transactions
        if t.transaction_type == "Income"
    )

    expenses = sum(
        t.amount for t in transactions
        if t.transaction_type == "Expense"
    )

    savings = income - expenses

    today = date.today()

    chart_labels = []
    monthly_income = []
    monthly_expenses = []

    for offset in range(5, -1, -1):

        month = today.month - offset
        year = today.year

        while month <= 0:
            month += 12
            year -= 1

        month_transactions = [
            t for t in transactions
            if t.transaction_date.month == month
            and t.transaction_date.year == year
        ]

        month_income = sum(
            t.amount for t in month_transactions
            if t.transaction_type == "Income"
        )

        month_expenses = sum(
            t.amount for t in month_transactions
            if t.transaction_type == "Expense"
        )

        chart_labels.append(
            date(year, month, 1).strftime("%b %Y")
        )

        monthly_income.append(month_income)
        monthly_expenses.append(month_expenses)

    return render_template(
        "dashboard.html",
        user=current_user,
        transactions=transactions,
        budgets=budgets,
        income=income,
        expenses=expenses,
        savings=savings,
        chart_labels=chart_labels,
        monthly_income=monthly_income,
        monthly_expenses=monthly_expenses
    )


# --------------------------------------------------
# USER PROFILE
# --------------------------------------------------

@app.route("/profile")
@login_required
def profile():
    user = current_user
    return render_template("profile.html", user=user)


@app.route("/edit-profile", methods=["GET", "POST"])
@login_required
def edit_profile():

    user = current_user

    if request.method == "POST":

        username = request.form.get("username", "").strip()
        photo = request.files.get("profile_photo")
        remove_photo = request.form.get("remove_photo")

        if not username:
            flash("Username cannot be empty.", "danger")
            return redirect(url_for("edit_profile"))

        existing_user = User.query.filter(
            User.username == username,
            User.id != user.id
        ).first()

        if existing_user:
            flash("This username is already taken.", "danger")
            return redirect(url_for("edit_profile"))

        user.username = username

        if remove_photo == "yes" and user.profile_photo:
            old_path = os.path.join(
                app.static_folder,
                user.profile_photo
            )

            if os.path.isfile(old_path):
                os.remove(old_path)

            user.profile_photo = None

        if photo and photo.filename:

            allowed_extensions = {"png", "jpg", "jpeg", "webp"}
            extension = photo.filename.rsplit(".", 1)[-1].lower()

            if extension not in allowed_extensions:
                flash(
                    "Only PNG, JPG, JPEG and WEBP images are allowed.",
                    "danger"
                )
                return redirect(url_for("edit_profile"))

            upload_folder = os.path.join(
                app.static_folder,
                "uploads",
                "profile_photos"
            )

            os.makedirs(upload_folder, exist_ok=True)

            filename = f"{uuid.uuid4().hex}.{extension}"
            photo_path = os.path.join(upload_folder, filename)

            photo.save(photo_path)

            if user.profile_photo:
                old_path = os.path.join(
                    app.static_folder,
                    user.profile_photo
                )

                if os.path.isfile(old_path):
                    os.remove(old_path)

            user.profile_photo = f"uploads/profile_photos/{filename}"

        db.session.commit()

        flash("Profile updated successfully!", "success")
        return redirect(url_for("profile"))

    return render_template("edit_profile.html", user=user)


# --------------------------------------------------
# ADMIN DASHBOARD
# --------------------------------------------------

@app.route("/admin")
@login_required
def admin_dashboard():

    if not current_user.is_admin:
        abort(403)

    active_limit = datetime.utcnow() - timedelta(minutes=5)

    total_users = User.query.filter_by(is_admin=False).count()

    active_users = User.query.filter(
        User.is_admin.is_(False),
        User.is_blocked.is_(False),
        User.last_seen >= active_limit
    ).count()

    total_transactions = Transaction.query.count()

    total_income = db.session.query(
        func.coalesce(func.sum(Transaction.amount), 0)
    ).filter(
        Transaction.transaction_type == "Income"
    ).scalar()

    total_expenses = db.session.query(
        func.coalesce(func.sum(Transaction.amount), 0)
    ).filter(
        Transaction.transaction_type == "Expense"
    ).scalar()

    total_budgets = Budget.query.count()

    recent_users = User.query.filter_by(
        is_admin=False
    ).order_by(User.id.desc()).limit(10).all()

    all_users = User.query.filter_by(
        is_admin=False
    ).order_by(User.id.desc()).all()

    return render_template(
        "admin_dashboard.html",
        total_users=total_users,
        active_users=active_users,
        total_transactions=total_transactions,
        total_income=total_income,
        total_expenses=total_expenses,
        total_budgets=total_budgets,
        recent_users=recent_users,
        all_users=all_users,
        active_limit=active_limit
    )


# --------------------------------------------------
# ADMIN: ADVANCED ANALYTICS
# --------------------------------------------------

@app.route("/admin/analytics")
@login_required
def admin_analytics():

    if not current_user.is_admin:
        abort(403)

    today = date.today()

    chart_labels = []
    monthly_income = []
    monthly_expenses = []

    for offset in range(11, -1, -1):

        month = today.month - offset
        year = today.year

        while month <= 0:
            month += 12
            year -= 1

        start_date = date(year, month, 1)

        if month == 12:
            end_date = date(year + 1, 1, 1)
        else:
            end_date = date(year, month + 1, 1)

        income = db.session.query(
            func.coalesce(func.sum(Transaction.amount), 0)
        ).filter(
            Transaction.transaction_type == "Income",
            Transaction.transaction_date >= start_date,
            Transaction.transaction_date < end_date
        ).scalar()

        expenses = db.session.query(
            func.coalesce(func.sum(Transaction.amount), 0)
        ).filter(
            Transaction.transaction_type == "Expense",
            Transaction.transaction_date >= start_date,
            Transaction.transaction_date < end_date
        ).scalar()

        chart_labels.append(start_date.strftime("%b %Y"))
        monthly_income.append(float(income))
        monthly_expenses.append(float(expenses))

    try:
        selected_month = int(request.args.get("month", today.month))
        selected_year = int(request.args.get("year", today.year))

        if selected_month not in range(1, 13):
            selected_month = today.month

        if selected_year < 2000 or selected_year > 2100:
            selected_year = today.year

    except (ValueError, TypeError):
        selected_month = today.month
        selected_year = today.year

    transaction_dates = db.session.query(
        Transaction.transaction_date
    ).distinct().all()

    available_years = set(range(2020, today.year + 1))

    for item in transaction_dates:
        if item[0]:
            available_years.add(item[0].year)

    available_years = sorted(available_years, reverse=True)

    start_date = date(selected_year, selected_month, 1)

    if selected_month == 12:
        end_date = date(selected_year + 1, 1, 1)
    else:
        end_date = date(selected_year, selected_month + 1, 1)

    category_results = db.session.query(
        Transaction.category,
        func.sum(Transaction.amount)
    ).filter(
        Transaction.transaction_type == "Expense",
        Transaction.transaction_date >= start_date,
        Transaction.transaction_date < end_date
    ).group_by(
        Transaction.category
    ).all()

    category_labels = []
    category_expenses = []

    for category, amount in category_results:
        category_labels.append(category or "Other")
        category_expenses.append(float(amount or 0))

    return render_template(
        "admin_analytics.html",
        chart_labels=chart_labels,
        monthly_income=monthly_income,
        monthly_expenses=monthly_expenses,
        category_labels=category_labels,
        category_expenses=category_expenses,
        selected_month=selected_month,
        selected_year=selected_year,
        available_years=available_years
    )


# --------------------------------------------------
# ADMIN: USER MANAGEMENT WITH SEARCH
# --------------------------------------------------

@app.route("/admin/users")
@login_required
def manage_users():

    if not current_user.is_admin:
        abort(403)

    search = request.args.get("search", "").strip()

    query = User.query.filter_by(is_admin=False)

    if search:
        search_term = f"%{search}%"

        query = query.filter(
            or_(
                User.username.ilike(search_term),
                User.email.ilike(search_term),
                User.phone.ilike(search_term)
            )
        )

    users = query.order_by(User.id.desc()).all()

    active_limit = datetime.utcnow() - timedelta(minutes=5)

    return render_template(
        "manage_users.html",
        users=users,
        search=search,
        active_limit=active_limit
    )


# --------------------------------------------------
# ADMIN: VIEW COMPLETE USER DETAILS
# --------------------------------------------------

@app.route("/admin/user/<int:user_id>")
@login_required
def user_details(user_id):

    if not current_user.is_admin:
        abort(403)

    user = get_managed_user(user_id)

    transactions = Transaction.query.filter_by(
        user_id=user.id
    ).order_by(Transaction.transaction_date.desc()).all()

    budgets = Budget.query.filter_by(
        user_id=user.id
    ).order_by(Budget.year.desc(), Budget.month.desc()).all()

    total_income = sum(
        t.amount for t in transactions
        if t.transaction_type == "Income"
    )

    total_expenses = sum(
        t.amount for t in transactions
        if t.transaction_type == "Expense"
    )

    total_savings = total_income - total_expenses

    return render_template(
        "user_details.html",
        user=user,
        transactions=transactions,
        budgets=budgets,
        total_income=total_income,
        total_expenses=total_expenses,
        total_savings=total_savings
    )


# --------------------------------------------------
# ADMIN: EDIT USER
# --------------------------------------------------

@app.route("/admin/user/<int:user_id>/edit", methods=["GET", "POST"])
@login_required
def edit_user(user_id):

    if not current_user.is_admin:
        abort(403)

    user = get_managed_user(user_id)

    if request.method == "POST":

        username = request.form.get("username", "").strip()
        email = request.form.get("email", "").strip().lower()

        if not username or not email:
            flash(
                "Username and email are required.",
                "danger"
            )
            return redirect(url_for("edit_user", user_id=user.id))

        existing_email = User.query.filter(
            User.email == email,
            User.id != user.id
        ).first()

        if existing_email:
            flash(
                "This email is already used by another account.",
                "danger"
            )
            return redirect(url_for("edit_user", user_id=user.id))

        user.username = username
        user.email = email

        db.session.commit()

        flash("User details updated successfully.", "success")
        return redirect(url_for("user_details", user_id=user.id))

    return render_template("edit_user.html", user=user)


# --------------------------------------------------
# ADMIN: RESET USER PASSWORD
# --------------------------------------------------

@app.route("/admin/user/<int:user_id>/reset-password", methods=["GET", "POST"])
@login_required
def reset_user_password(user_id):

    if not current_user.is_admin:
        abort(403)

    user = get_managed_user(user_id)

    if request.method == "POST":

        password = request.form.get("password", "")
        confirm_password = request.form.get("confirm_password", "")

        if len(password) < 6:
            flash("Password must be at least 6 characters.", "danger")

        elif password != confirm_password:
            flash("Passwords do not match.", "danger")

        else:
            user.password = generate_password_hash(password)
            db.session.commit()

            flash(
                "User password reset successfully!",
                "success"
            )
            return redirect(url_for("user_details", user_id=user.id))

    return render_template("reset_user_password.html", user=user)


# --------------------------------------------------
# ADMIN: BLOCK / UNBLOCK USER
# --------------------------------------------------

@app.route("/admin/user/<int:user_id>/toggle-block", methods=["POST"])
@login_required
def toggle_user_block(user_id):

    if not current_user.is_admin:
        abort(403)

    user = get_managed_user(user_id)

    user.is_blocked = not user.is_blocked

    db.session.commit()

    if user.is_blocked:
        flash(f"{user.username} has been blocked.", "success")
    else:
        flash(f"{user.username} has been unblocked.", "success")

    return redirect(
        request.referrer or url_for("manage_users")
    )


# --------------------------------------------------
# ADMIN: DELETE USER
# --------------------------------------------------

@app.route("/admin/user/<int:user_id>/delete", methods=["POST"])
@login_required
def delete_user(user_id):

    if not current_user.is_admin:
        abort(403)

    user = get_managed_user(user_id)

    Transaction.query.filter_by(user_id=user.id).delete(
        synchronize_session=False
    )

    Budget.query.filter_by(user_id=user.id).delete(
        synchronize_session=False
    )

    username = user.username

    # Remove support chat messages and chat before deleting user.
    chat = SupportChat.query.filter_by(user_id=user.id).first()

    if chat:
        ChatMessage.query.filter_by(chat_id=chat.id).delete(
            synchronize_session=False
        )
        db.session.delete(chat)

    db.session.delete(user)
    db.session.commit()

    flash(
        f"User {username} and their associated records were deleted.",
        "success"
    )

    return redirect(url_for("manage_users"))


# --------------------------------------------------
# LOGOUT
# --------------------------------------------------

@app.route("/logout")
@login_required
def logout():

    logout_user()

    flash("You have been logged out.", "success")
    return redirect(url_for("home"))


# --------------------------------------------------
# ADD INCOME
# --------------------------------------------------

@app.route("/income", methods=["GET", "POST"])
@login_required
def add_income():

    if current_user.is_admin:
        abort(403)

    if request.method == "POST":

        category = request.form.get("category")
        amount = request.form.get("amount", type=float)
        transaction_date = request.form.get("transaction_date")
        description = request.form.get("description")

        if not category or not amount or amount <= 0 or not transaction_date:
            flash("Please enter valid income details.", "danger")
            return redirect(url_for("add_income"))

        try:
            selected_date = date.fromisoformat(transaction_date)
        except ValueError:
            flash("Invalid date.", "danger")
            return redirect(url_for("add_income"))

        if selected_date > date.today():
            flash(
                "Future dates are not allowed. Please select today or an earlier date.",
                "danger"
            )
            return redirect(url_for("add_income"))

        record = Transaction(
            user_id=current_user.id,
            transaction_type="Income",
            category=category,
            amount=amount,
            transaction_date=selected_date,
            description=description
        )

        db.session.add(record)
        db.session.commit()

        flash("Income added successfully!", "success")
        return redirect(url_for("dashboard"))

    return render_template(
        "transaction_form.html",
        form_type="Income",
        today=date.today().isoformat()
    )


# --------------------------------------------------
# ADD EXPENSE
# --------------------------------------------------

@app.route("/expense", methods=["GET", "POST"])
@login_required
def add_expense():

    if current_user.is_admin:
        abort(403)

    if request.method == "POST":

        category = request.form.get("category")
        amount = request.form.get("amount", type=float)
        transaction_date = request.form.get("transaction_date")
        description = request.form.get("description")

        if not category or not amount or amount <= 0 or not transaction_date:
            flash("Please enter valid expense details.", "danger")
            return redirect(url_for("add_expense"))

        try:
            selected_date = date.fromisoformat(transaction_date)
        except ValueError:
            flash("Invalid date.", "danger")
            return redirect(url_for("add_expense"))

        if selected_date > date.today():
            flash(
                "Future dates are not allowed. Please select today or an earlier date.",
                "danger"
            )
            return redirect(url_for("add_expense"))

        record = Transaction(
            user_id=current_user.id,
            transaction_type="Expense",
            category=category,
            amount=amount,
            transaction_date=selected_date,
            description=description
        )

        db.session.add(record)
        db.session.commit()

        flash("Expense added successfully!", "success")
        return redirect(url_for("dashboard"))

    return render_template(
        "transaction_form.html",
        form_type="Expense",
        today=date.today().isoformat()
    )


# --------------------------------------------------
# MANAGE BUDGET
# --------------------------------------------------

@app.route("/budget", methods=["GET", "POST"])
@login_required
def manage_budget():

    if current_user.is_admin:
        abort(403)

    if request.method == "POST":

        category = request.form.get("category", "").strip()
        monthly_limit = request.form.get("monthly_limit", type=float)
        month = request.form.get("month", type=int)
        year = request.form.get("year", type=int)

        if (
            not category
            or monthly_limit is None
            or monthly_limit <= 0
            or month is None
            or month < 1
            or month > 12
            or year is None
            or year < 2000
            or year > 2100
        ):
            flash("Please enter valid budget details.", "danger")
            return redirect(url_for("manage_budget"))

        today = date.today()

        if (year, month) > (today.year, today.month):
            flash(
                "Future month budgets are not allowed. Select the current month or an earlier month.",
                "danger"
            )
            return redirect(url_for("manage_budget"))

        existing_budget = Budget.query.filter_by(
            user_id=current_user.id,
            category=category,
            month=month,
            year=year
        ).first()

        if existing_budget:
            existing_budget.monthly_limit = monthly_limit
            flash("Existing budget updated successfully!", "success")

        else:
            new_budget = Budget(
                user_id=current_user.id,
                category=category,
                monthly_limit=monthly_limit,
                month=month,
                year=year
            )

            db.session.add(new_budget)
            flash("New budget added successfully!", "success")

        db.session.commit()
        return redirect(url_for("dashboard"))

    return render_template("budget_form.html")


# --------------------------------------------------
# REPORTS AND ANALYTICS
# --------------------------------------------------

@app.route("/reports")
@login_required
def reports():

    if current_user.is_admin:
        abort(403)

    all_transactions = Transaction.query.filter_by(
        user_id=current_user.id
    ).order_by(Transaction.transaction_date.desc()).all()

    years = sorted(
        set(t.transaction_date.year for t in all_transactions),
        reverse=True
    )

    current_year = date.today().year

    selected_year = request.args.get("year", type=int)

    if selected_year not in years:
        selected_year = years[0] if years else current_year

    selected_month = request.args.get("month", type=int)

    if selected_month not in range(1, 13):
        selected_month = date.today().month

    transactions = [
        t for t in all_transactions
        if t.transaction_date.year == selected_year
        and t.transaction_date.month == selected_month
    ]

    total_income = sum(
        t.amount for t in transactions
        if t.transaction_type == "Income"
    )

    total_expenses = sum(
        t.amount for t in transactions
        if t.transaction_type == "Expense"
    )

    total_savings = total_income - total_expenses

    expense_categories = {}

    for t in transactions:
        if t.transaction_type == "Expense":
            expense_categories[t.category] = (
                expense_categories.get(t.category, 0) + t.amount
            )

    month_names = [
        "January", "February", "March", "April",
        "May", "June", "July", "August",
        "September", "October", "November", "December"
    ]

    monthly_reports = [{
        "month": month_names[selected_month - 1],
        "income": total_income,
        "expenses": total_expenses,
        "savings": total_savings
    }]

    return render_template(
        "reports.html",
        transactions=transactions,
        total_income=total_income,
        total_expenses=total_expenses,
        total_savings=total_savings,
        expense_categories=expense_categories,
        monthly_reports=monthly_reports,
        years=years,
        selected_year=selected_year,
        selected_month=selected_month
    )


# --------------------------------------------------
# RUN APPLICATION
# --------------------------------------------------

if __name__ == "__main__":
    socketio.run(app, debug=True)
