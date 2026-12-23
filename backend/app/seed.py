import argparse
from getpass import getpass

from sqlalchemy.dialects.postgresql import insert

from app.config import Settings
from app.database import Database
from app.models import User
from app.schemas import RegisterInput
from app.security import passwords


def seed_user(db, email: str, password: str, role: str) -> int | None:
    if role not in {"user", "admin"}:
        raise ValueError("Unknown role")
    payload = RegisterInput(email=email, password=password)
    return db.scalar(
        insert(User).values(email=payload.email.lower(), password_hash=passwords.hash(payload.password), role=role)
        .on_conflict_do_nothing(index_elements=[User.email]).returning(User.id)
    )


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("email")
    parser.add_argument("--role", choices=("user", "admin"), default="user")
    args = parser.parse_args()
    password = getpass("Password: ")
    database = Database(Settings().database_url.get_secret_value())
    try:
        with database.sessions.begin() as db:
            user_id = seed_user(db, args.email, password, args.role)
    except ValueError:
        parser.error("Enter a valid email and a password of 8–128 characters with a letter and a digit")
    finally:
        database.engine.dispose()
    print("User created." if user_id is not None else "Email already exists. Existing account unchanged.")


if __name__ == "__main__":
    main()

