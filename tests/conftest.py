import os
import sys

# Dummy connection strings so app.routers.admin can be imported.
# SQLAlchemy creates engines lazily, so nothing connects to a database.
os.environ.setdefault("ASYNC_DB_URL", "postgresql+asyncpg://user:pass@localhost:5432/testdb")
os.environ.setdefault("DATABASE_URL", "postgresql+asyncpg://user:pass@localhost:5432/testdb")
os.environ.setdefault("SYNC_DB_URL", "postgresql+psycopg2://user:pass@localhost:5432/testdb")

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
