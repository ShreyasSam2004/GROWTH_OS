from alembic import context
from sqlalchemy import create_engine, pool

from growthos.config import get_settings
from growthos.models import Base

# Created by hand in 0002 because the ORM cannot express them.
HAND_WRITTEN = {"uq_approvals_open", "ix_knowledge_fts"}


def include_object(_obj, name, type_, _reflected, _compare_to) -> bool:
    return not (type_ == "index" and name in HAND_WRITTEN)


def run() -> None:
    engine = create_engine(get_settings().database_url, poolclass=pool.NullPool)
    with engine.connect() as connection:
        context.configure(connection=connection, target_metadata=Base.metadata,
                          include_object=include_object)
        with context.begin_transaction():
            context.run_migrations()


run()
