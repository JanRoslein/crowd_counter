import os
from pathlib import Path

from flask import Flask
from flask_babel import (
    Babel,
    format_currency,
    format_date,
    format_datetime,
    format_decimal,
    format_number,
    format_percent,
    format_timedelta,
    lazy_gettext,
)
from flask_login import LoginManager
from flask_sqlalchemy import SQLAlchemy
from sqlalchemy import text

from .config import Config
from .i18n import DEFAULT_LOCALE, get_locale, locale_options, status_label

db = SQLAlchemy()
login_manager = LoginManager()
login_manager.login_view = "main.login"
login_manager.login_message_category = "info"
# Translated at request time (lazy) so the login redirect follows the user's language.
login_manager.login_message = lazy_gettext("Please log in to access this page.")

babel = Babel()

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

    # i18n: catalogs live in <repo>/translations/<locale>/LC_MESSAGES/messages.{po,mo}.
    babel.init_app(
        app,
        default_locale=DEFAULT_LOCALE,
        default_translation_directories=str(Path(app.root_path).parent / "translations"),
        locale_selector=get_locale,
    )
    # flask-babel injects gettext/ngettext/pgettext/npgettext; expose the `_` alias
    # plus the locale registry so templates can render the language switcher.
    app.jinja_env.globals["_"] = app.jinja_env.globals["gettext"]
    app.jinja_env.globals["status_label"] = status_label
    # Locale-aware number/date helpers (flask-babel ships them; not auto-injected).
    app.jinja_env.globals.update(
        format_number=format_number,
        format_decimal=format_decimal,
        format_percent=format_percent,
        format_currency=format_currency,
        format_date=format_date,
        format_datetime=format_datetime,
        format_timedelta=format_timedelta,
    )

    @app.context_processor
    def _i18n_context():
        return {
            "supported_languages": locale_options(),
            "current_locale": get_locale(),
        }

    from .routes import main_bp

    app.register_blueprint(main_bp)

    from . import models  # noqa: F401

    init_db(app)

    return app
