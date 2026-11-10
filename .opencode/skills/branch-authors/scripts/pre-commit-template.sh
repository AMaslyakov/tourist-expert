#!/bin/sh
# Шаблон pre-commit хука branch-authors (режим: только блокировка).
# Установка: скопировать в .git/hooks/pre-commit и chmod +x.
set -eu
BRANCH="$(git branch --show-current 2>/dev/null || true)"
EXPECTED=""
if [ -f .authors.yml ] && [ -n "$BRANCH" ]; then
  EXPECTED="$(grep -E "^${BRANCH}:" .authors.yml || true)"
else
  echo "warning: нет .authors.yml — проверка автора пропущена" >&2
fi
if [ -n "$EXPECTED" ]; then
  EXP_NAME="$(echo "$EXPECTED" | sed -E 's/.*name: "([^"]+)".*/\1/')"
  EXP_EMAIL="$(echo "$EXPECTED" | sed -E 's/.*email: "([^"]+)".*/\1/')"
  CUR_NAME="$(git config user.name || true)"
  CUR_EMAIL="$(git config user.email || true)"
  if [ "$CUR_NAME" != "$EXP_NAME" ] || [ "$CUR_EMAIL" != "$EXP_EMAIL" ]; then
    echo "BLOCKED: ветка '$BRANCH' закреплена за $EXP_NAME <$EXP_EMAIL>," >&2
    echo "а текущий автор $CUR_NAME <$CUR_EMAIL>." >&2
    echo "Коммит для этой ветки:" >&2
    echo "  git -c user.name=\"$EXP_NAME\" -c user.email=\"$EXP_EMAIL\" commit" >&2
    exit 1
  fi
fi
TRACES="$(git diff --cached --name-only | grep -E '^(AGENTS\.md|PLAN\.md|tmp/|.misc/)|\.log$' || true)"
if [ -n "$TRACES" ]; then
  echo "BLOCKED: агентские следы в коммите:" >&2
  echo "$TRACES" >&2
  exit 1
fi
