from datetime import UTC, datetime

from pydantic import ValidationError
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.errors import APIError
from app.models import AppSetting, User
from app.schemas import SettingAudit, SettingsOutput, SettingsValues
from app.setting_defaults import DEFAULT_SETTINGS


def _setting_rows(db: Session, *, lock: bool = False) -> dict[str, AppSetting]:
    query = select(AppSetting).where(AppSetting.key.in_(DEFAULT_SETTINGS)).order_by(AppSetting.key)
    if lock:
        query = query.with_for_update()
    rows = {row.key: row for row in db.scalars(query)}
    if rows.keys() != DEFAULT_SETTINGS.keys():
        raise APIError(503, "settings_unavailable", "Run the database migrations to initialize settings")
    return rows


def _typed_values(rows: dict[str, AppSetting]) -> SettingsValues:
    try:
        parsed = {}
        for key, default in DEFAULT_SETTINGS.items():
            value = rows[key].value
            if isinstance(default, bool):
                parsed[key] = {"true": True, "false": False}[value]
            elif isinstance(default, int):
                parsed[key] = int(value)
            else:
                parsed[key] = value
        return SettingsValues(**parsed)
    except (ValueError, KeyError):
        raise APIError(503, "settings_unavailable", "Stored settings are invalid") from None


def _output(rows: dict[str, AppSetting], values: SettingsValues) -> SettingsOutput:
    return SettingsOutput(
        **values.model_dump(),
        audit={key: SettingAudit(updated_at=row.updated_at, updated_by=row.updated_by)
               for key, row in rows.items()},
    )


def read_settings(db: Session) -> SettingsOutput:
    rows = _setting_rows(db)
    return _output(rows, _typed_values(rows))


def effective_personal_cps(db: Session, user: User) -> int:
    if user.personal_cps_override is not None:
        return user.personal_cps_override
    setting = db.get(AppSetting, "personal_cps")
    if setting is None:
        raise APIError(503, "settings_unavailable", "Run the database migrations to initialize settings")
    try:
        return int(setting.value)
    except ValueError:
        raise APIError(503, "settings_unavailable", "Stored settings are invalid") from None


def update_settings(db: Session, patch: dict, admin_id: int) -> SettingsOutput:
    rows = _setting_rows(db, lock=True)
    current = _typed_values(rows).model_dump()
    try:
        updated = SettingsValues.model_validate(current | patch)
    except ValidationError:
        raise APIError(422, "invalid_settings", "One or more settings have invalid values") from None
    if updated.personal_cps > updated.global_cps:
        raise APIError(422, "personal_cps_exceeds_global", "Personal CPS cannot exceed global CPS")
    if updated.mock_min_duration_seconds > updated.mock_max_duration_seconds:
        raise APIError(422, "invalid_duration_range", "Minimum mock duration cannot exceed maximum")
    if updated.global_cps < current["global_cps"]:
        max_override = db.scalar(select(func.max(User.personal_cps_override)))
        if max_override is not None and max_override > updated.global_cps:
            raise APIError(409, "override_exceeds_global", "Clear or lower conflicting user CPS overrides first")
    now = datetime.now(UTC)
    for key, value in updated.model_dump().items():
        if value != current[key]:
            row = rows[key]
            row.value = str(value).lower() if isinstance(value, bool) else str(value)
            row.updated_by = admin_id
            row.updated_at = now
    result = _output(rows, updated)
    db.commit()
    return result


def update_override(db: Session, user_id: int, override: int | None) -> tuple[User, int]:
    # Lock settings in the same order as a global update before touching a user.
    settings = _typed_values(_setting_rows(db, lock=True))
    user = db.scalar(select(User).where(User.id == user_id).with_for_update())
    if user is None:
        raise APIError(404, "user_not_found", "User not found")
    if override is not None and override > settings.global_cps:
        raise APIError(422, "personal_cps_exceeds_global", "Personal CPS cannot exceed global CPS")
    user.personal_cps_override = override
    db.commit()
    return user, settings.personal_cps if override is None else override

