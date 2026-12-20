"""Database connection and session management."""

from sqlalchemy import create_engine
from sqlalchemy.orm import DeclarativeBase, sessionmaker

from app.config import get_settings

settings = get_settings()

engine = create_engine(
    settings.database_url,
    echo=settings.database_echo,
    connect_args={"check_same_thread": False} if "sqlite" in settings.database_url else {}
)

SessionLocal = sessionmaker(autocommit=False, autoflush=False, bind=engine)


class Base(DeclarativeBase):
    """Base class for all database models."""
    pass


def get_db():
    """Dependency for getting database session."""
    db = SessionLocal()
    try:
        yield db
    except Exception:
        db.rollback()
        raise
    finally:
        db.close()


def init_db():
    """Prepare the schema.

    Development SQLite files are created and patched in place so a fresh clone
    just works. Every other database is owned by Alembic: run
    ``alembic upgrade head`` before starting the app.
    """
    import app.db.models  # noqa: F401  (registers tables)

    if settings.database_url.startswith("sqlite") and settings.environment == "development":
        Base.metadata.create_all(bind=engine)
        _add_missing_sqlite_columns(engine)
        with engine.begin() as conn:
            hash_plaintext_api_keys(conn)


def _add_missing_sqlite_columns(bind) -> None:
    """Add columns that newer models declare to an older development database."""
    from sqlalchemy import inspect, text

    inspector = inspect(bind)
    with bind.begin() as conn:
        for table in Base.metadata.sorted_tables:
            present = {c["name"] for c in inspector.get_columns(table.name)}
            for column in table.columns:
                if column.name in present:
                    continue
                kind = column.type.compile(dialect=bind.dialect)
                ddl = f'ALTER TABLE "{table.name}" ADD COLUMN "{column.name}" {kind}'
                if column.server_default is not None:
                    default = column.server_default.arg
                    value = "0" if not isinstance(default, str) else f"'{default}'"
                    ddl += f" DEFAULT {value}"
                conn.execute(text(ddl))


def hash_plaintext_api_keys(conn) -> None:
    """Replace API keys stored in plain text by older versions with their hash."""
    from sqlalchemy import text

    from app.db.models import hash_secret

    rows = conn.execute(text("SELECT id, key FROM api_keys WHERE key LIKE 'di_%'")).fetchall()
    for key_id, key in rows:
        conn.execute(
            text("UPDATE api_keys SET key = :h, key_prefix = :p WHERE id = :i"),
            {"h": hash_secret(key), "p": key[:10], "i": key_id},
        )
