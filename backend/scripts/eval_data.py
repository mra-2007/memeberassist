"""Synthetic database preparation for reproducible evaluations."""

from datetime import date
from typing import Any
from uuid import uuid4
import json
import hashlib

from sqlalchemy import delete, func, select
from sqlalchemy.engine import make_url

from app.db.models import (
    Accumulator,
    AuditLog,
    Conversation,
    AppealLetter,
    Upload,
    Claim,
    DataSource,
    Member,
    PaRequest,
    ProviderMemberLink,
    Refill,
    User,
)
from app.db.session import session_scope
from app.config import get_settings
from scripts.make_synthetic_data import (
    POPULATION,
    check_demo_preconditions,
    run,
)
from scripts._common import record_source


SEED_KEY = "evaluation_seed"

SYNTHETIC_MODELS = (
    Member,
    Claim,
    PaRequest,
    Refill,
    Accumulator,
    ProviderMemberLink,
    User,
)


def assert_synthetic(session: Any) -> None:
    """Refuse destructive operations on non-synthetic records."""
    for model in SYNTHETIC_MODELS:
        count = session.scalar(
            select(func.count())
            .select_from(model)
            .where(model.is_synthetic.is_not(True))
        )
        if count:
            raise ValueError(
                f"Unsafe database: {model.__tablename__} "
                "contains non-synthetic records."
            )


def dataset_counts(session: Any) -> dict[str, int]:
    """Count the core synthetic records."""
    return {
        model.__tablename__: int(
            session.scalar(select(func.count()).select_from(model)) or 0
        )
        for model in SYNTHETIC_MODELS
    }


def dataset_fingerprint(session: Any) -> str:
    """Detect changes to core synthetic records, not just row counts."""
    digest = hashlib.sha256()

    for model in SYNTHETIC_MODELS:
        table = model.__table__
        rows = session.execute(select(table)).mappings()
        encoded = sorted(
            json.dumps(dict(row), sort_keys=True, default=str)
            for row in rows
        )
        digest.update(table.name.encode())
        digest.update(json.dumps(encoded).encode())

    return digest.hexdigest()


def reseed_database() -> dict[str, Any]:
    """Reset the synthetic demo dataset in one transaction."""
    today = date.today()
    settings = get_settings()
    url = make_url(settings.database_url)

    if (
        settings.app_env != "development"
        or url.get_backend_name() != "postgresql"
        or url.host not in {"localhost", "127.0.0.1", "::1"}
        or url.database not in {
            "memberassist_eval",
            "memberassist_hygiene_test",
        }
    ):
        raise ValueError(
            "Reseeding requires a dedicated local evaluation database "
            "in the development environment."
        )

    with session_scope() as session:
        assert_synthetic(session)

        # An explicit demo reset starts a new audit history.
        session.execute(delete(AuditLog))

        run(session, population=POPULATION, today=today)
        check_demo_preconditions(session, get_settings().plan_year)

        metadata = {
            "seed_id": str(uuid4()),
            "seed_date": today.isoformat(),
            "counts": dataset_counts(session),
            "fingerprint": dataset_fingerprint(session),
        }

        record_source(
            session,
            key=SEED_KEY,
            name="Evaluation synthetic dataset",
            url="",
            licence_note="Synthetic demo data",
            row_count=metadata["counts"]["members"],
            notes=json.dumps(metadata),
        )

    return metadata


def validate_database(*, resume: bool = False) -> dict[str, Any]:
    """Require a known evaluation dataset with unchanged core counts."""
    with session_scope() as session:
        assert_synthetic(session)

        source = session.scalar(
            select(DataSource).where(DataSource.key == SEED_KEY)
        )

        if source is None or not source.notes:
            raise ValueError(
                "No evaluation seed metadata. Run eval --reseed first."
            )

        metadata = json.loads(source.notes)

        if metadata["counts"] != dataset_counts(session):
            raise ValueError(
                "Database pollution detected: core record counts changed. "
                "Run eval --reseed before starting a new evaluation."
            )

        if metadata.get("fingerprint") != dataset_fingerprint(session):
            raise ValueError(
                "Database pollution detected: synthetic records changed. "
                "Run eval --reseed before starting a new evaluation."
            )

        check_demo_preconditions(session, get_settings().plan_year)

        if not resume:
            for model in (Conversation, AppealLetter, Upload, AuditLog):
                count = session.scalar(
                    select(func.count()).select_from(model)
                )
                if count:
                    raise ValueError(
                        f"Database pollution: {model.__tablename__} "
                        f"contains {count} existing records. "
                        "Run eval --reseed first."
                    )

        return metadata
