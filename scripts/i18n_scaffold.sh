#!/usr/bin/env bash
# One-time scaffolding: create translations/<locale>/LC_MESSAGES/messages.po for
# every supported locale (app/i18n.py SUPPORTED_LOCALES), from messages.pot.
# Run `scripts/i18n_update.sh` first to (re)generate messages.pot.
set -euo pipefail

PYBABEL="${PYBABEL:-pybabel}"

if [[ ! -f messages.pot ]]; then
  echo "messages.pot missing; run scripts/i18n_update.sh first" >&2
  exit 1
fi

langs=$(python -c "import sys; sys.path.insert(0,'.'); from app.i18n import SUPPORTED_LOCALES as L; print(' '.join(L))")

for lang in $langs; do
  if [[ -f "translations/$lang/LC_MESSAGES/messages.po" ]]; then
    echo "exists, skipping: translations/$lang/LC_MESSAGES/messages.po"
  else
    "$PYBABEL" init -i messages.pot -d translations -l "$lang"
  fi
done

echo "scaffolds ready"
