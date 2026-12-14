"""Create the first platform administrator from an interactive terminal."""

from getpass import getpass

from sqlalchemy.orm import Session

from app.database import SessionLocal, init_db
from app.models import UserModel, WorkspaceMemberModel
from app.security.auth import ensure_default_workspace, hash_password


def main() -> None:
    init_db()
    email = input("Administrator email: ").strip().lower()
    full_name = input("Administrator full name: ").strip()
    password = getpass("Password (at least 12 characters): ")
    confirm = getpass("Confirm password: ")

    if "@" not in email or "." not in email.rsplit("@", 1)[-1]:
        raise SystemExit("A valid email address is required.")
    if not full_name:
        raise SystemExit("A full name is required.")
    if len(password) < 12:
        raise SystemExit("Password must be at least 12 characters.")
    if password != confirm:
        raise SystemExit("Passwords do not match.")

    db: Session = SessionLocal()
    try:
        if db.query(UserModel).count() != 0:
            raise SystemExit("Bootstrap is allowed only when the user table is empty.")
        workspace = ensure_default_workspace(db)
        user = UserModel(
            email=email,
            full_name=full_name,
            password_hash=hash_password(password),
            role="admin",
        )
        db.add(user)
        db.flush()
        db.add(WorkspaceMemberModel(workspace_id=workspace.id, user_id=user.id, role="admin"))
        db.commit()
        print(f"Administrator created for {email}. You can now sign in to Aether Intelligence.")
    except Exception:
        db.rollback()
        raise
    finally:
        db.close()


if __name__ == "__main__":
    main()
