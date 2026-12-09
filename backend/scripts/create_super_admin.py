
import getpass

from sqlalchemy import select

from app.core.security import hash_password
from app.db.session import SessionLocal
from app.models.admin import Admin, AdminRole


def create_super_admin() -> None:
    name = input("Admin name: ").strip()
    email = input("Admin email: ").strip().lower()

    if not name or not email:
        print("Name and email are required.")
        return

    password = getpass.getpass("Password: ")
    confirm_password = getpass.getpass("Confirm password: ")

    if password != confirm_password:
        print("Passwords do not match.")
        return

    if len(password) < 12:
        print("Password must contain at least 12 characters.")
        return

    with SessionLocal() as db:
        existing_admin = db.scalar(
            select(Admin).where(Admin.email == email)
        )

        if existing_admin is not None:
            print("An admin with this email already exists.")
            return

        admin = Admin(
            name=name,
            email=email,
            password_hash=hash_password(password),
            role=AdminRole.SUPER_ADMIN,
            is_active=True,
        )

        db.add(admin)

        try:
            db.commit()
            print("SUPER_ADMIN created successfully.")
        except Exception:
            db.rollback()
            raise


if __name__ == "__main__":
    create_super_admin()
