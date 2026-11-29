"""Sengatan basis data SQLite (WAL) + sesi SQLAlchemy."""
from __future__ import annotations

from collections.abc import Iterator
from contextlib import contextmanager

from sqlalchemy import create_engine, event, text
from sqlalchemy.orm import DeclarativeBase, Session, sessionmaker


class Base(DeclarativeBase):
    pass


def make_engine(db_path: str, echo: bool = False):
    eng = create_engine(f"sqlite:///{db_path}", echo=echo, future=True,
                        connect_args={"check_same_thread": False, "timeout": 30})

    @event.listens_for(eng, "connect")
    def _fk_on(dbapi_conn, _rec):
        cur = dbapi_conn.cursor()
        cur.execute("PRAGMA foreign_keys=ON")
        cur.execute("PRAGMA journal_mode=WAL")
        cur.close()

    return eng


SessionFactory = sessionmaker(bind=None, class_=Session, expire_on_commit=False, future=True)


def new_session_factory(engine) -> sessionmaker:
    return sessionmaker(bind=engine, class_=Session, expire_on_commit=False, future=True)


def begin_immediate(db: Session) -> None:
    """Mulai transaksi tulis sebelum membaca data yang akan diubah.

    Transaksi baca-lalu-tulis yang snapshot-nya didahului commit penulis lain
    gagal dengan SQLITE_BUSY_SNAPSHOT dan tidak menghormati busy timeout.
    BEGIN IMMEDIATE membuat penulis kedua menunggu, lalu membaca data terbaru.
    Pemanggil wajib tidak memiliki perubahan tertunda.
    """
    if db.in_transaction():
        db.commit()
    db.execute(text("BEGIN IMMEDIATE"))


@contextmanager
def session_scope(factory: sessionmaker) -> Iterator[Session]:
    s = factory()
    try:
        yield s
        s.commit()
    except BaseException:
        s.rollback()
        raise
    finally:
        s.close()
