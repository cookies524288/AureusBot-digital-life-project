"""Alembic migration connection setup; schema revisions are maintained separately."""

import os
import sqlite3
from logging.config import fileConfig
from pathlib import Path

from alembic import context
from sqlalchemy import create_engine
from sqlalchemy.engine import URL, Connection
from sqlalchemy.pool import NullPool

config = context.config
if config.config_file_name is not None:
    fileConfig(config.config_file_name, disable_existing_loggers=False)


def run_migrations_offline() -> None:
    """Render SQL without connecting to an application database."""
    context.configure(
        url=config.get_main_option("sqlalchemy.url"),
        literal_binds=True,
        dialect_opts={"paramstyle": "named"},
    )
    with context.begin_transaction():
        context.run_migrations()


def run_migrations_online() -> None:
    """Use a supplied connection or an explicit database path."""
    connection = config.attributes.get("connection")
    if connection is not None:
        _run_connection_migrations(connection)
        return

    raw_path = os.environ.get("AUREUS_DB_PATH")
    if not raw_path:
        raise RuntimeError("迁移需要 config.attributes['connection'] 或 AUREUS_DB_PATH")
    database_path = Path(raw_path).expanduser()
    if not database_path.is_absolute():
        raise RuntimeError("AUREUS_DB_PATH 必须是绝对路径")
    engine = create_engine(
        URL.create("sqlite", database=str(database_path)),
        poolclass=NullPool,
        connect_args={"timeout": 1.0},
    )
    try:
        with engine.connect() as connection:
            _run_connection_migrations(connection)
    finally:
        engine.dispose()


def _run_connection_migrations(connection: Connection) -> None:
    _configure_connection(connection)
    context.configure(connection=connection, render_as_batch=True, transactional_ddl=True)
    with context.begin_transaction():
        driver = connection.connection.driver_connection
        if isinstance(driver, sqlite3.Connection) and not driver.in_transaction:
            connection.exec_driver_sql("BEGIN IMMEDIATE")
        context.run_migrations()


def _configure_connection(connection: Connection) -> None:
    had_transaction = connection.in_transaction()
    connection.exec_driver_sql("PRAGMA foreign_keys=ON")
    connection.exec_driver_sql("PRAGMA busy_timeout=1000")
    if not had_transaction:
        connection.commit()


if context.is_offline_mode():
    run_migrations_offline()
else:
    run_migrations_online()
