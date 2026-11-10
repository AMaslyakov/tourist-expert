#!/bin/sh
# Копирует версионированный pre-commit хук из scripts/ в .git/hooks/.
set -eu
HOOK_SRC="scripts/pre-commit"
HOOK_DST=".git/hooks/pre-commit"
if [ ! -f "$HOOK_SRC" ]; then
  echo "Нет $HOOK_SRC — сначала создайте хук (см. скилл branch-authors, шаг 3)." >&2
  exit 1
fi
cp "$HOOK_SRC" "$HOOK_DST"
chmod +x "$HOOK_DST"
echo "Хук установлен: $HOOK_DST"
