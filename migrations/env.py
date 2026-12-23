from alembic import context

from app.core.config import Settings
from app.db.session import database_engine
from app.db.users import Base

engine = database_engine(Settings())
try:
    with engine.connect() as connection:
        context.configure(connection=connection, target_metadata=Base.metadata)
        with context.begin_transaction():
            context.run_migrations()
finally:
    engine.dispose()
