"""Runtime flags stored in ``settings_flags`` (for example the kill switch).

Every change is audited in the same transaction. Reads hit the database each
time on purpose: the outbox relay checks ``writes_paused`` before every write,
which is how the kill switch stops new writes within a second (PLAN.md C7).
"""

from __future__ import annotations

from typing import Any

from sqlalchemy import func, select
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.orm import Session

from faxfhir_platform.audit import object_ref, record_event
from faxfhir_platform.db.models import SettingsFlag

WRITES_PAUSED = "writes_paused"


def get_flag(session: Session, key: str, default: Any = None) -> Any:
    value = session.execute(select(SettingsFlag.value).where(SettingsFlag.key == key)).first()
    return default if value is None else value[0]


def set_flag(session: Session, key: str, value: Any, *, actor: str) -> None:
    """Upsert a flag and audit the change. Flag values are configuration, never PHI."""
    stmt = insert(SettingsFlag).values(key=key, value=value, updated_by=actor)
    stmt = stmt.on_conflict_do_update(
        index_elements=[SettingsFlag.key],
        set_={"value": stmt.excluded.value, "updated_by": actor, "updated_at": func.now()},
    )
    session.execute(stmt)
    record_event(
        session,
        actor=actor,
        action="settings.flag_changed",
        object_ref=object_ref("settings_flag", key),
        payload={"key": key, "value": value},
        detail={"flag": key},
    )


def writes_paused(session: Session) -> bool:
    """Kill switch state. Fails closed: a missing or malformed flag counts as paused."""
    value = get_flag(session, WRITES_PAUSED, default=True)
    return value is not False
