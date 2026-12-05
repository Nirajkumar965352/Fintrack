
from app import app, db, User
from werkzeug.security import generate_password_hash
from getpass import getpass

with app.app_context():
    email = input("Admin Email: ").strip().lower()
    username = input("Admin Username: ").strip()

    password = getpass("New Admin Password: ")

    if len(password) < 6:
        print("Password must be at least 6 characters.")
    else:
        user = User.query.filter_by(email=email).first()

        if user:
            user.is_admin = True
            user.is_blocked = False
            user.password = generate_password_hash(password)
            print("Existing account converted to Admin.")
        else:
            user = User(
                username=username,
                email=email,
                password=generate_password_hash(password),
                is_admin=True,
                is_blocked=False
            )
            db.session.add(user)
            print("New Admin account created.")

        db.session.commit()
        print("Admin setup successful!")
