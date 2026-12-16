from sqlalchemy import URL, Engine, create_engine
from sqlalchemy.orm import Session, sessionmaker

from boatrace_crawler.config import DatabaseSettings


def make_engine(settings: DatabaseSettings) -> Engine:
    if settings.db_password is None:
        raise ValueError("DB_PASSWORD を設定してください。")
    url = URL.create(
        "mysql+pymysql",
        username=settings.db_user,
        password=settings.db_password.get_secret_value(),
        host=settings.db_host,
        port=settings.db_port,
        database=settings.db_name,
        query={"charset": "utf8mb4"},
    )
    return create_engine(
        url,
        connect_args={"connect_timeout": 5},
        pool_pre_ping=True,
        hide_parameters=True,
    )


def make_sessions(engine: Engine) -> sessionmaker[Session]:
    return sessionmaker(engine)
