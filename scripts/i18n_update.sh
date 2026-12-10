#!/usr/bin/env bash
# Re-extract msgids, update every scaffolded locale, recompile .mo catalogs.
# Run from the repository root inside the conda env (conda activate crowd-counter).
set -euo pipefail

PYBABEL="${PYBABEL:-pybabel}"

"$PYBABEL" extract -F babel.cfg \
  -k _ -k gettext -k ngettext:1,2 -k pgettext -k npgettext -k lazy_gettext \
  -o messages.pot .

"$PYBABEL" update -i messages.pot -d translations
"$PYBABEL" compile -d translations

echo "i18n catalogs updated + compiled. Review 'fuzzy' entries before shipping."
