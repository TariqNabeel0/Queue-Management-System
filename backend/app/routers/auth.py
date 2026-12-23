from fastapi import APIRouter, Request
from sqlalchemy import select
from sqlalchemy.dialects.postgresql import insert

from app.errors import APIError
from app.models import User
from app.schemas import CurrentUserOutput, LoginInput, RegisterInput, TokenOutput, UserOutput
from app.security import CurrentUser, DB, DUMMY_HASH, create_token, passwords, unauthorized
from app.services.settings_admin import effective_personal_cps

router = APIRouter(prefix="/auth", tags=["authentication"])


@router.post("/register", response_model=UserOutput, status_code=201)
def register(payload: RegisterInput, db: DB):
    statement = (
        insert(User).values(email=payload.email.lower(), password_hash=passwords.hash(payload.password),
                            full_name=payload.full_name)
        .on_conflict_do_nothing(index_elements=[User.email]).returning(User)
    )
    user = db.scalar(statement)
    if user is None:
        raise APIError(409, "email_exists", "Email is already registered")
    db.commit()
    return user


@router.post("/login", response_model=TokenOutput)
def login(payload: LoginInput, request: Request, db: DB):
    user = db.scalar(select(User).where(User.email == payload.email.lower()))
    valid = passwords.verify(payload.password, DUMMY_HASH if user is None else user.password_hash)
    if user is None or not valid or not user.is_active:
        raise unauthorized("invalid_credentials", "Invalid email or password")
    return TokenOutput(access_token=create_token(user, request.app.state.settings))


@router.get("/me", response_model=CurrentUserOutput)
def me(user: CurrentUser, db: DB):
    return CurrentUserOutput(
        **UserOutput.model_validate(user).model_dump(), personal_cps_override=user.personal_cps_override,
        effective_personal_cps=effective_personal_cps(db, user),
    )

