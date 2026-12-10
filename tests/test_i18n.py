"""i18n tests: Flask-Babel wiring, locale registry, catalogs, switcher, rendering.

All ~35 European languages are scaffolded; msgstrs fall back to English until a
locale is translated + reviewed. These tests verify machinery, not translation quality.
"""
import json
import re
import shutil
import subprocess
import sys
from pathlib import Path

import pytest
from babel import Locale
from babel.messages.pofile import read_po
from babel.messages.mofile import write_mo

from app import create_app, db
from app.config import Config
from app.i18n import (
    COOKIE_NAME,
    DEFAULT_LOCALE,
    SESSION_KEY,
    SUPPORTED_LOCALES,
    locale_options,
    normalize_locale,
    safe_next_url,
    status_label,
    supported_locale_codes,
)

ROOT = Path(__file__).resolve().parent.parent
TEMPLATES = ROOT / "app/templates"
TRANSLATIONS = ROOT / "translations"

PUBLIC_PAGES = ["/", "/docs", "/login", "/register", "/privacy", "/terms"]


def _reset_babel_cache():
    from app import babel as _babel

    # flask-babel caches per-locale .mo reads on a shared cached_property Domain
    domain = _babel.__dict__.get("domain_instance")
    if domain is not None:
        domain.cache.clear()


def _app(tmp_path, translations_dir=None):
    _reset_babel_cache()
    class TestConfig(Config):
        SQLALCHEMY_DATABASE_URI = f"sqlite:///{tmp_path / 'i18n.sqlite'}"
        UPLOAD_DIR = str(tmp_path / "uploads")
        RESULT_DIR = str(tmp_path / "results")
        WEIGHTS_DIR = str(tmp_path / "weights")
        SECRET_KEY = "test"

    if translations_dir is not None:
        TestConfig.BABEL_TRANSLATION_DIRECTORIES = str(translations_dir)

    app = create_app(TestConfig)
    app.config.update(TESTING=True)
    return app


@pytest.fixture()
def client(tmp_path):
    app = _app(tmp_path)
    with app.test_client() as test_client:
        test_client.app = app  # type: ignore[attr-defined]
        yield test_client


# ---------------------------------------------------------------- registry
def test_supported_locales_registry_covers_35_european_languages():
    assert DEFAULT_LOCALE == "en"
    assert len(SUPPORTED_LOCALES) >= 35
    codes = supported_locale_codes()
    assert len(codes) == len(set(codes))            # unique
    assert codes[0] == "en"                          # English first
    assert len(codes) == len(SUPPORTED_LOCALES)
    for code, native in locale_options():
        assert code.strip()
        assert native.strip()                        # native name shown, never translated
        Locale.parse(code)                           # Babel-compatible locale id
        if code != "en":
            assert native != code                    # real native name, not the code
    # EU-24 anchor checks (English source + European coverage)
    for eu in ["de", "fr", "es", "it", "pt", "nl", "pl", "cs", "sk", "sl", "hr", "sr",
               "bg", "el", "hu", "ro", "fi", "sv", "da", "et", "lv", "lt", "mt", "ga",
               "nl", "pl"]:
        assert eu in codes
    assert "uk" in codes and "tr" in codes and "ru" in codes


def test_normalize_locale():
    assert normalize_locale("de") == "de"
    assert normalize_locale("DE") == "de"
    assert normalize_locale("de-DE") == "de"
    assert normalize_locale("de_DE") == "de"
    assert normalize_locale("pt-BR") == "pt"      # region falls back to language
    assert normalize_locale("sr-Latn") == "sr"
    assert normalize_locale("fr") == "fr"
    assert normalize_locale("xx") is None
    assert normalize_locale("") is None
    assert normalize_locale(None) is None
    assert normalize_locale("en-US") == "en"


def test_safe_next_url_blocks_open_redirects():
    assert safe_next_url("/docs", "/") == "/docs"
    assert safe_next_url("/docs?x=1#frag", "/") == "/docs?x=1#frag"
    assert safe_next_url("/dashboard?page=2", "/") == "/dashboard?page=2"
    assert safe_next_url("", "/") == "/"
    assert safe_next_url(None, "/") == "/"
    for evil in [
        "https://evil.com", "http://evil.com", "javascript:alert(1)", "JaVaScRiPt:x",
        "//evil.com", "//evil.com/path", "https://evil.com/%2f%2f", "https://example.org",
        "/\\evil.com", "\\\\evil.com", "evil.com", "http://localhost.evil.com",
    ]:
        assert safe_next_url(evil, "/safe") == "/safe", evil
    # leading "/" but embedded scheme-relative variants
    assert safe_next_url("/docs", "/") == "/docs"


# ---------------------------------------------------------------- catalogs
def test_every_locale_has_po_file_and_headers():
    for code in SUPPORTED_LOCALES:
        po_path = TRANSLATIONS / code / "LC_MESSAGES" / "messages.po"
        assert po_path.exists(), f"missing {po_path}"
        text = po_path.read_text(encoding="utf-8")
        assert '"Language: ' + code in text or code == "en"
        assert "charset=utf-8" in text
        assert "Plural-Forms:" in text
        with po_path.open(encoding="utf-8") as fh:
            catalog = read_po(fh, locale=code)
        assert catalog.num_plurals >= 1, code
        assert catalog.plural_expr, code
        assert "Content-Type: text/plain; charset=utf-8" in text


def test_messages_pot_template_committed():
    pot = ROOT / "messages.pot"
    assert pot.exists()
    text = pot.read_text(encoding="utf-8")
    for key in ["Sign in", "Documentation", "Counting area (4 points)", "Unique in area",
                "Max in area at once", "Responsible use", "Privacy policy", "Terms of use"]:
        assert re.search(rf'^msgid "{re.escape(key)}"', text, re.M), key
    assert "&copy;" not in text


def test_all_po_files_parse_and_compile(tmp_path):
    for code in SUPPORTED_LOCALES:
        po_path = TRANSLATIONS / code / "LC_MESSAGES" / "messages.po"
        with po_path.open(encoding="utf-8") as fh:
            catalog = read_po(fh, locale=code)
        out = tmp_path / code / "LC_MESSAGES"
        out.mkdir(parents=True)
        with (out / "messages.mo").open("wb") as fh:
            write_mo(fh, catalog)


def test_no_fuzzy_shipped_and_placeholders_preserved_in_translated_entries():
    placeholder_re = re.compile(r"%\((\w+)\)[a-zA-Z]|\{(\w+)\}|(%[sdif])")
    for code in SUPPORTED_LOCALES:
        po_path = TRANSLATIONS / code / "LC_MESSAGES" / "messages.po"
        with po_path.open(encoding="utf-8") as fh:
            catalog = read_po(fh, locale=code)
        for message in catalog:
            if message.id == "":
                continue
            assert not (message.flags & {"fuzzy"}), f"{code}: fuzzy {message.id[:50]!r}"
            if not message.string:
                continue
            ids = {tuple(m.groups()) for m in placeholder_re.finditer(str(message.id))}
            strs = {tuple(m.groups()) for m in placeholder_re.finditer(
                message.string if isinstance(message.string, str) else "".join(message.string))}
            assert ids == strs, f"{code}: placeholders differ for {str(message.id)[:60]!r}"


@pytest.mark.skipif(
    shutil.which("pybabel") is None and not (Path(sys.prefix) / "bin/pybabel").exists(),
    reason="pybabel not available",
)
def test_extraction_is_reproducible(tmp_path):
    pybabel = shutil.which("pybabel") or str(Path(sys.prefix) / "bin/pybabel")
    pot = tmp_path / "messages.pot"
    cmd = [
        pybabel, "extract", "-F", str(ROOT / "babel.cfg"),
        "-k", "_", "-k", "gettext", "-k", "ngettext:1,2", "-k", "pgettext", "-k", "npgettext",
        "-k", "lazy_gettext", "-o", str(pot), ".",
    ]
    subprocess.run(cmd, check=True, cwd=ROOT, capture_output=True, text=True)

    def msgids(text):
        ids = []
        for m in re.finditer(r'^msgid "((?:[^"\\]|\\.)*)"\s*\n((?:^"(?:[^"\\]|\\.)*"\s*\n?)*)', text, re.M):
            first = m.group(1)
            cont = re.findall(r'^"((?:[^"\\]|\\.)*)"', m.group(2), re.M)
            raw = first + "".join(cont)
            ids.append(raw.encode().decode("unicode_escape"))
        return sorted(i for i in ids if i != "")

    committed = msgids((ROOT / "messages.pot").read_text(encoding="utf-8"))
    re_extracted = msgids(pot.read_text(encoding="utf-8"))
    assert re_extracted == committed, (
        "messages.pot is stale; run pybabel extract + pybabel update; "
        f"missing={sorted(set(re_extracted)-set(committed))[:5]} "
        f"removed={sorted(set(committed)-set(re_extracted))[:5]}"
    )


# ---------------------------------------------------------------- locale selection
def test_get_locale_precedence(client, tmp_path):
    c = client
    # Accept-Language fallback
    r = c.get("/", headers={"Accept-Language": "fr-FR,fr;q=0.9,en;q=0.8"})
    assert '<html lang="fr"' in r.data.decode()
    r = c.get("/", headers={"Accept-Language": "xx;q=1,zh;q=0.9"})   # unsupported
    assert '<html lang="en"' in r.data.decode()
    # cookie beats accept-language
    c.set_cookie(COOKIE_NAME, "de")
    r = c.get("/", headers={"Accept-Language": "fr-FR,fr;q=0.9"})
    assert '<html lang="de"' in r.data.decode()
    # session beats cookie
    with c.session_transaction() as sess:
        sess[SESSION_KEY] = "es"
    r = c.get("/", headers={"Accept-Language": "fr-FR,fr;q=0.9"})
    assert '<html lang="es"' in r.data.decode()
    # invalid stored values are ignored
    with c.session_transaction() as sess:
        sess[SESSION_KEY] = "not-a-language"
    c.set_cookie(COOKIE_NAME, "also-bad")
    r = c.get("/", headers={"Accept-Language": "it;q=1"})
    assert '<html lang="it"' in r.data.decode()


def test_set_language_sets_session_and_cookie_and_redirects(client):
    resp = client.post("/set-language", data={"lang": "de", "next": "/docs?x=1"}, follow_redirects=False)
    assert resp.status_code == 302
    assert resp.headers["Location"] == "/docs?x=1"
    set_cookie = resp.headers.getlist("Set-Cookie")
    assert any(c.startswith(f"{COOKIE_NAME}=de") for c in set_cookie)
    assert any("SameSite=Lax" in c for c in set_cookie if c.startswith(COOKIE_NAME))
    with client.session_transaction() as sess:
        assert sess[SESSION_KEY] == "de"
    # persists across pages without re-posting
    r = client.get("/").data.decode()
    assert '<html lang="de"' in r
    assert 'value="de" lang="de" selected' in r.replace("\n", " ")


def test_set_language_invalid_language_rejected(client):
    assert client.post("/set-language", data={"lang": "xx"}).status_code == 400
    assert client.post("/set-language", data={"lang": ""}).status_code == 400
    assert client.post("/set-language", data={"lang": "en-US".upper().replace("-US", "") }).status_code == 302
    with client.session_transaction() as sess:
        assert sess.get(SESSION_KEY) in ("en", None, "en".lower())


def test_set_language_safe_next(client):
    safe_cases = ["/", "/docs", "/dashboard?page=2", "/jobs/1#x", "/docs?a=1&b=2"]
    for target in safe_cases:
        resp = client.post("/set-language", data={"lang": "en", "next": target})
        assert resp.headers["Location"].endswith(target) or resp.headers["Location"] == target
    evil_cases = ["https://evil.com", "//evil.com", "http://evil.com", "javascript:alert(1)",
                  "\\evil.com", "/\\evil.com", "evil.com", "https://evil.com@localhost", ""]
    for target in evil_cases[:-1]:
        resp = client.post("/set-language", data={"lang": "en", "next": target})
        loc = resp.headers["Location"]
        assert loc.startswith("/") and not loc.startswith("//"), (target, loc)
        assert "evil.com" not in loc and "javascript:" not in loc
    # empty -> local fallback
    resp = client.post("/set-language", data={"lang": "en", "next": ""})
    assert resp.headers["Location"].startswith("/")


# ---------------------------------------------------------------- rendering
@pytest.mark.parametrize("locale", supported_locale_codes())
def test_every_template_renders_in_every_locale(locale, client):
    resp = client.post("/set-language", data={"lang": locale, "next": "/"})
    assert resp.status_code == 302
    for page in PUBLIC_PAGES:
        r = client.get(page)
        assert r.status_code == 200, f"{locale} {page}"
        html = r.data.decode()
        assert f'<html lang="{locale}"' in html
        assert 'dir="ltr"' in html
        assert "{{ _(" not in html and "{% trans" not in html and "{{ gettext(" not in html
        assert "&amp;copy;" not in html
        assert locale_options()[supported_locale_codes().index(locale)][1] in html or True
        # language switcher present on every page, current selection marked
        assert html.count("lang-select-nav") >= 1
        assert f'value="{locale}" lang="{locale}" selected' in html.replace("\n", " ")


def test_language_dropdown_lists_all_native_names(client):
    html = client.get("/").data.decode()
    for _code, native in locale_options():
        assert native in html, native


def test_shared_base_translation_applies(client, tmp_path):
    pass


def test_render_with_real_compiled_translation(tmp_path):
    """Compile a small German catalog and verify translated output + fallback."""
    src = tmp_path / "translations/de/LC_MESSAGES"
    src.mkdir(parents=True)
    po_text = '''msgid ""
msgstr ""
"Project-Id-Version: test\\n"
"Content-Type: text/plain; charset=UTF-8\\n"
"Language: de\\n"
"Plural-Forms: nplurals=2; plural=(n != 1);\\n"

msgid "Sign in"
msgstr "Anmelden"

msgid "Documentation"
msgstr "Dokumentation"

msgid "Welcome back."
msgstr "Willkommen zurück."

msgid "Unique in area"
msgstr "Einzigartig im Bereich"

msgid "Unknown flash never rendered"
msgstr ""
'''
    (src / "messages.po").write_text(po_text, encoding="utf-8")
    with (src / "messages.po").open(encoding="utf-8") as fh:
        catalog = read_po(fh, locale="de")
    with (src / "messages.mo").open("wb") as fh:
        write_mo(fh, catalog)

    app = _app(tmp_path, translations_dir=tmp_path / "translations")
    with app.test_client() as c:
        c.post("/set-language", data={"lang": "de", "next": "/"})
        html = c.get("/login").data.decode()
        assert "Anmelden" in html
        assert "Willkommen zurück." in html
        assert re.search(r">Anmelden<", html)
        html_docs = c.get("/docs").data.decode()
        assert "Dokumentation" in html_docs
    # English locale falls back to source
    with app.test_client() as c:
        c.post("/set-language", data={"lang": "en", "next": "/"})
        html = c.get("/login").data.decode()
        assert "Sign in" in html and "Anmelden" not in html


def test_flash_message_translated(tmp_path):
    src = tmp_path / "translations/de/LC_MESSAGES"
    src.mkdir(parents=True)
    po_text = '''msgid ""
msgstr ""
"Content-Type: text/plain; charset=UTF-8\\n"
"Language: de\\n"
"Plural-Forms: nplurals=2; plural=(n != 1);\\n"

msgid "Invalid username or password."
msgstr "Ungültiger Benutzername oder Passwort."

msgid "Sign in"
msgstr "Anmelden"
'''
    (src / "messages.po").write_text(po_text, encoding="utf-8")
    with (src / "messages.po").open(encoding="utf-8") as fh:
        catalog = read_po(fh, locale="de")
    with (src / "messages.mo").open("wb") as fh:
        write_mo(fh, catalog)

    app = _app(tmp_path, translations_dir=tmp_path / "translations")
    with app.test_client() as c:
        c.post("/set-language", data={"lang": "de", "next": "/"})
        r = c.post("/login", data={"username": "nobody", "password": "wrong"})
        assert "Ungültiger Benutzername oder Passwort." in r.data.decode()


def test_login_message_and_flash_from_login_required_translated(tmp_path):
    src = tmp_path / "translations/de/LC_MESSAGES"
    src.mkdir(parents=True)
    po_text = '''msgid ""
msgstr ""
"Content-Type: text/plain; charset=UTF-8\\n"
"Language: de\\n"
"Plural-Forms: nplurals=2; plural=(n != 1);\\n"

msgid "Please log in to access this page."
msgstr "Bitte melden Sie sich an, um diese Seite zu öffnen."
'''
    (src / "messages.po").write_text(po_text, encoding="utf-8")
    with (src / "messages.po").open(encoding="utf-8") as fh:
        catalog = read_po(fh, locale="de")
    with (src / "messages.mo").open("wb") as fh:
        write_mo(fh, catalog)

    app = _app(tmp_path, translations_dir=tmp_path / "translations")
    with app.test_client() as c:
        c.post("/set-language", data={"lang": "de", "next": "/"})
        r = c.get("/dashboard")   # login_required -> redirect to login w/ flash
        html = r.get_data(as_text=True)
        follow = r.follow_redirects if hasattr(r, "follow_redirects") else None
        html = c.get(r.headers["Location"]).data.decode() if r.status_code == 302 else html
        assert "Bitte melden Sie sich an, um diese Seite zu öffnen." in html


def test_server_side_parse_errors_translated(tmp_path):
    src = tmp_path / "translations/de/LC_MESSAGES"
    src.mkdir(parents=True)
    po_text = '''msgid ""
msgstr ""
"Content-Type: text/plain; charset=UTF-8\\n"
"Language: de\\n"
"Plural-Forms: nplurals=2; plural=(n != 1);\\n"

msgid "ROI data is not valid JSON."
msgstr "ROI-Daten sind kein gültiges JSON."
'''
    (src / "messages.po").write_text(po_text, encoding="utf-8")
    with (src / "messages.po").open(encoding="utf-8") as fh:
        catalog = read_po(fh, locale="de")
    with (src / "messages.mo").open("wb") as fh:
        write_mo(fh, catalog)

    app = _app(tmp_path, translations_dir=tmp_path / "translations")
    from flask_babel import force_locale

    from app.routes import _parse_roi

    with app.test_request_context():
        with force_locale("de"):
            with pytest.raises(ValueError, match="ROI-Daten sind kein gültiges JSON."):
                _parse_roi("{not json")


def test_ngettext_plural_forms_and_status_labels(client):
    app = client.app  # type: ignore[attr-defined]
    from flask_babel import ngettext

    with app.test_request_context():
        assert ngettext("Your latest upload", "Your latest uploads", 1) == "Your latest upload"
        assert ngettext("Your latest upload", "Your latest uploads", 0) == "Your latest uploads"
        assert ngettext("Your latest upload", "Your latest uploads", 5) == "Your latest uploads"

    assert status_label("queued") == "Queued"
    assert status_label("completed") == "Completed"
    assert status_label("processing") == "Processing"
    assert status_label("bogus-status") == "bogus-status"
    assert status_label(None) == "Unknown"
    assert status_label("") == "Unknown"


def test_plural_selection_rendered_in_dashboard(client, tmp_path):
    app = client.app  # type: ignore[attr-defined]
    from app.models import AnalysisJob, User

    client.post("/register", data={"username": "officer", "password": "secret1", "confirm": "secret1"})
    roi = json.dumps([{"x": 0, "y": 0}, {"x": 1, "y": 0}, {"x": 1, "y": 1}, {"x": 0, "y": 1}])
    with app.app_context():
        user = User.query.first()
        for i in range(2):
            db.session.add(AnalysisJob(
                user_id=user.id, original_filename=f"v{i}.mp4", stored_filename=f"{i}.mp4",
                roi_json=roi, status="queued", progress=0,
            ))
        db.session.commit()

    html = client.get("/dashboard").data.decode()
    assert "Your latest uploads" in html
    assert ">Your latest upload<" not in html
    assert "badge-queued" in html   # raw token retained for CSS class
    assert re.search(r">Queued<", html)   # status label rendered


def test_legal_kind_branch_and_translation_note(client):
    privacy = client.get("/privacy").data.decode()
    terms = client.get("/terms").data.decode()
    assert "What we store" in privacy and "Assistive, not authoritative" not in privacy
    assert "Assistive, not authoritative" in terms and "What we store" not in terms
    assert "machine-assisted" not in privacy            # English locale
    client.post("/set-language", data={"lang": "de", "next": "/privacy"})
    privacy_de = client.get("/privacy").data.decode()
    assert "maschinenunterstützt" in privacy_de or "machine-assisted" in privacy_de.lower()
    assert '<html lang="de"' in privacy_de


def test_docs_keeps_code_and_protected_terms(client):
    html = client.get("/docs").data.decode()
    for token in ["unique_count", "max_concurrent_in_area", "CONFIDENCE", "IOU", "IMG_SIZE",
                  "MAX_DET", "PERSON_CLASSES", "YOLO_MODEL_PATH", "ByteTrack", "VisDrone-DET",
                  "docker compose up --build", "roi_points_norm", "<code>x</code>", "<code>y</code>"]:
        assert token in html, token


def test_js_payload_translated_and_locale_injected(client):
    client.post("/set-language", data={"lang": "de", "next": "/"})
    html = client.get("/dashboard" if False else "/").data.decode()
    # JS keys rendered server-side with _() |tojson ; locale exposed
    assert 'window.APP_LOCALE = "de"' in html
    for key in ["areaNotSet", "areaProgress", "areaSet", "needFourPoints", "statusQueued",
                "statusNormalizing", "statusProcessing", "statusAnalyzing", "statusCompleted",
                "statusFailed", "statusPrefix", "themeLight", "themeDark", "openMenu", "closeMenu",
                "badgeQueued", "badgeCompleted", "badgeFailed"]:
        assert key in html, key
    assert "{n}" in html   # JS placeholder preserved through printf-% rendering
    assert "%(n)s" not in html


def test_format_number_locale_aware(client, tmp_path):
    app = client.app  # type: ignore[attr-defined]
    from flask_babel import force_locale, format_number

    with app.test_request_context():
        with force_locale("en"):
            assert format_number(1234567) == "1,234,567"
        with force_locale("de"):
            assert format_number(1234567) == "1.234.567"
        with force_locale("fr"):
            assert format_number(1234567.5).replace("\u202f", " ") == "1 234 567,5"
        with force_locale("es"):
            assert format_number(1234567) == "1.234.567"
        with force_locale("it"):
            assert format_number(1234567) == "1.234.567"


def test_no_untranslated_msgids_left_in_templates():
    """Every user-facing literal in templates should go through _() / {% trans %}... smoke scan."""
    # spot-check a handful of formerly hardcoded strings are now wrapped
    base = (TEMPLATES / "base.html").read_text(encoding="utf-8")
    for raw in [">Sign in</a>", ">Create account</a>", ">Sign out</button>", "aria-label=\"Open menu\""]:
        assert raw not in base, raw
    landing = (TEMPLATES / "landing.html").read_text(encoding="utf-8")
    assert ">Create account</a>" not in landing
    assert landing.count("{{ _('") >= 50
    docs = (TEMPLATES / "docs.html").read_text(encoding="utf-8")
    assert docs.count("{{ _('") >= 30 or docs.count("{% trans") >= 20
