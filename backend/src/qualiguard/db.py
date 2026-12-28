"""Engine and session factory construction."""

from sqlalchemy import Engine, create_engine
from sqlalchemy.orm import Session, sessionmaker

SessionFactory = sessionmaker[Session]


def make_engine(
    url: str, pool_size: int = 5, *, application_name: str = "qualiguard"
) -> Engine:
    # Hosts hand out postgresql:// URLs; SQLAlchemy needs the driver named.
    url = url.replace("postgresql://", "postgresql+psycopg://", 1)
    return create_engine(
        url,
        pool_size=pool_size,
        max_overflow=0,
        pool_timeout=10,
        pool_pre_ping=True,  # a sleeping hosted database drops idle connections
        hide_parameters=True,  # keep bound values out of logged errors
        # Transaction-pooling proxies cannot keep server-side prepared statements.
        connect_args={"prepare_threshold": None, "connect_timeout": 10,
                      "application_name": application_name},
    )


def make_session_factory(engine: Engine) -> SessionFactory:
    return sessionmaker(engine, expire_on_commit=False)
