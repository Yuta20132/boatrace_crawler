from collections.abc import Iterator, Sequence
from contextlib import contextmanager

from sqlalchemy import Engine, func, select
from sqlalchemy.orm import Session, sessionmaker


@contextmanager
def job_lock(
    engine: Engine, key: str, also: Sequence[str] = ()
) -> Iterator[sessionmaker[Session]]:
    # ファイル単位のコミットをまたぐため、同一接続で名前付きロックを保持する。
    with engine.connect().execution_options(
        isolation_level="READ COMMITTED"
    ) as connection:
        held: list[str] = []
        try:
            for name in (key, *also):
                if connection.scalar(select(func.get_lock(name, 30))) != 1:
                    raise ValueError(f"{name}: 取り込みロックを取得できません")
                held.append(name)
            connection.commit()
            yield sessionmaker(connection)
        finally:
            for name in reversed(held):
                connection.execute(select(func.release_lock(name)))
