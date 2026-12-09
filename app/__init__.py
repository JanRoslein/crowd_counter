import os
from flask import Flask
from flask_login import LoginManager
from flask_sqlalchemy import SQLAlchemy
from sqlalchemy import text

from .config import Config

db = SQLAlchemy()
login_manager = LoginManager()
login_manager.login_view = "main.login"
login_manager.login_message_category = "info"

# Arbitrary app-specific key for the PostgreSQL advisory lock that serializes
# schema creation across concurrently booting processes. Must fit in bigint.
SCHEMA_INIT_ADVISORY_LOCK_KEY = 4_815_162_342


def init_db(app: Flask) -> None:
    """Create all tables, serialized across concurrently starting processes.

    Several processes (e.g. Gunicorn workers + a Celery worker, or web +
    worker containers) can call create_app() at the same time on a fresh
    database. Concurrent CREATE TABLE statements on PostgreSQL race in the
    system catalogs, failing with duplicate key violations such as
    "pg_type_typname_nsp_index" / "pg_class_relname_nsp_index". A session
    advisory lock makes schema creation run one process at a time; later
    processes then find the tables already present. On non-PostgreSQL
    backends (e.g. SQLite in tests) plain create_all() is used.
    """
    with app.app_context():
        engine = db.engine

        if engine.dialect.name == "postgresql":
            params = {"key": SCHEMA_INIT_ADVISORY_LOCK_KEY}
            acquire_lock = text("SELECT pg_advisory_lock(:key)")
            release_lock = text("SELECT pg_advisory_unlock(:key)")

            with engine.connect() as conn:
                conn.execute(acquire_lock, params).scalar()
                conn.commit()
                try:
                    db.create_all()
                finally:
                    conn.execute(release_lock, params).scalar()
                    conn.commit()
        else:
            db.create_all()


def create_app(config_class=Config):
    app = Flask(__name__)
    app.config.from_object(config_class)

    os.makedirs(app.config["UPLOAD_DIR"], exist_ok=True)
    os.makedirs(app.config["RESULT_DIR"], exist_ok=True)
    os.makedirs(app.config["WEIGHTS_DIR"], exist_ok=True)

    db.init_app(app)
    login_manager.init_app(app)

    from .routes import main_bp

    app.register_blueprint(main_bp)

    from . import models  # noqa: F401

    init_db(app)

    return app
