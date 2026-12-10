"""Locale registry and language-selection helpers for Flask-Babel.

The source language is English (`en`); every other supported locale falls back to
the English msgids until its catalog under ``translations/<code>/LC_MESSAGES/``
is translated *and* reviewed (see README "Translations"). Keep SUPPORTED_LOCALES
in sync with the directories scaffolded by ``scripts/i18n_scaffold.sh``;
re-extraction/update/compile: ``scripts/i18n_update.sh``.

Selection precedence (get_locale): explicit session choice > preference cookie >
Accept-Language negotiation > English. The dropdown in base.html posts to
main.set_language, which writes both the session and the cookie.
"""
from __future__ import annotations

from typing import List, Optional, Tuple
from urllib.parse import urlsplit

DEFAULT_LOCALE = "en"

# code -> native name shown in the language switcher (never translated).
# All entries are LTR European languages; codes are Babel/POSIX identifiers.
SUPPORTED_LOCALES: dict[str, str] = {
    "en": "English",
    "de": "Deutsch",
    "fr": "Français",
    "es": "Español",
    "it": "Italiano",
    "pt": "Português",
    "nl": "Nederlands",
    "pl": "Polski",
    "cs": "Čeština",
    "sk": "Slovenčina",
    "sl": "Slovenščina",
    "hr": "Hrvatski",
    "sr": "Српски",
    "mk": "Македонски",
    "bg": "Български",
    "el": "Ελληνικά",
    "hu": "Magyar",
    "ro": "Română",
    "fi": "Suomi",
    "sv": "Svenska",
    "da": "Dansk",
    "nb": "Norsk bokmål",
    "is": "Íslenska",
    "et": "Eesti",
    "lv": "Latviešu",
    "lt": "Lietuvių",
    "ga": "Gaeilge",
    "cy": "Cymraeg",
    "ca": "Català",
    "eu": "Euskara",
    "gl": "Galego",
    "mt": "Malti",
    "tr": "Türkçe",
    "uk": "Українська",
    "be": "Беларуская",
    "ru": "Русский",
}

SESSION_KEY = "language"
COOKIE_NAME = "cc_lang"
COOKIE_MAX_AGE_S = 365 * 24 * 3600


def supported_locale_codes() -> List[str]:
    return list(SUPPORTED_LOCALES)


def locale_options() -> List[Tuple[str, str]]:
    """(code, native name) pairs for the dropdown; English first."""
    return [(code, name) for code, name in SUPPORTED_LOCALES.items()]


def normalize_locale(value: Optional[str]) -> Optional[str]:
    """Map user/HTTP input to a supported code, or None.

    Accepts ``de``, ``DE``, ``de-DE``, ``de_DE``; region variants fall back to the
    language part when that is itself supported (e.g. ``pt-BR`` -> ``pt``).
    """
    if not value:
        return None
    v = str(value).strip().lower().replace("-", "_")
    if v in SUPPORTED_LOCALES:
        return v
    lang = v.split("_")[0]
    if lang in SUPPORTED_LOCALES:
        return lang
    return None


def get_locale() -> str:
    """Flask-Babel locale selector: session > cookie > Accept-Language > en."""
    from flask import request, session

    for candidate in (session.get(SESSION_KEY), request.cookies.get(COOKIE_NAME)):
        norm = normalize_locale(candidate)
        if norm:
            return norm
    best = request.accept_languages.best_match(list(SUPPORTED_LOCALES))
    return normalize_locale(best) or DEFAULT_LOCALE



def status_label(status: Optional[str]) -> str:
    """Translated short badge label for a job status token; unknown tokens pass through."""
    from flask_babel import gettext as _

    key = (status or "").strip().lower()
    labels = {
        "queued": _("Queued"),
        "pending": _("Pending"),
        "processing": _("Processing"),
        "normalizing": _("Normalizing"),
        "analyzing": _("Analyzing"),
        "completed": _("Completed"),
        "success": _("Success"),
        "failed": _("Failed"),
        "error": _("Error"),
    }
    return labels.get(key, key or _("Unknown"))


def safe_next_url(raw: Optional[str], fallback: str) -> str:
    """Return ``raw`` only when it is a same-site relative path (open-redirect guard)."""
    if not raw:
        return fallback
    parts = urlsplit(raw)
    if parts.scheme or parts.netloc:
        return fallback
    if not raw.startswith("/") or raw.startswith("//"):
        return fallback
    if "\\" in raw:  # some browsers normalize backslashes to slashes
        return fallback
    return raw