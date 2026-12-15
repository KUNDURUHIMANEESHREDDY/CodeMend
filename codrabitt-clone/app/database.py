from sqlalchemy.ext.asyncio import create_async_engine, AsyncSession, async_sessionmaker
from sqlalchemy.ext.declarative import declarative_base
import os

# Read database URL from environment, fall back to SQLite for testing
DB_HOST = os.getenv("POSTGRES_HOST", "localhost")
DB_PORT = int(os.getenv("POSTGRES_PORT", "5432"))
DB_NAME = os.getenv("POSTGRES_DB", "codrabitt")
DB_USER = os.getenv("POSTGRES_USER", "codrabitt_user")
DB_PASSWORD = os.getenv("POSTGRES_PASSWORD", "change_me")

# Use SQLite by default for testing; set POSTGRES_URL to override
# For async SQLite, use sqlite+aiosqlite:///
SQLALCHEMY_DATABASE_URL = os.getenv(
    "POSTGRES_URL",
    "sqlite+aiosqlite:///./codrabitt.db",  # Default to async SQLite for testing
)

# Configure connect args based on database type
if SQLALCHEMY_DATABASE_URL.startswith("sqlite"):
    connect_args = {"check_same_thread": False}
else:
    connect_args = {}

engine = create_async_engine(
    SQLALCHEMY_DATABASE_URL,
    pool_pre_ping=True,
    echo=False,
    connect_args=connect_args,
)

AsyncSessionLocal = async_sessionmaker(
    bind=engine, class_=AsyncSession, expire_on_commit=False
)

# Base for SQLAlchemy models - import from this in models.py
Base = declarative_base()


async def get_db():
    """FastAPI async dependency for database session."""
    async with AsyncSessionLocal() as db:
        yield db


async def init_db():
    """Initialize database tables."""
    async with engine.begin() as conn:
        await conn.run_sync(Base.metadata.create_all)
