#!/bin/sh
# Проверяет: хук исполняемый, .authors.yml есть, ветка замаплена, следов нет.
FAIL=0
[ -x .git/hooks/pre-commit ] || { echo "FAIL: нет исполняемого .git/hooks/pre-commit"; FAIL=1; }
[ -f .authors.yml ] || { echo "FAIL: нет .authors.yml"; FAIL=1; }
BRANCH="$(git branch --show-current 2>/dev/null)"
echo "Ветка: ${BRANCH:-unknown}"
if [ -f .authors.yml ] && [ -n "$BRANCH" ]; then
  grep -q "^${BRANCH}:" .authors.yml || { echo "WARN: ветка не замаплена в .authors.yml"; }
fi
TRACES="$(git diff --cached --name-only 2>/dev/null | grep -E '^(AGENTS\.md|PLAN\.md|tmp/|.misc/)|\.log$' || true)"
if [ -n "$TRACES" ]; then echo "FAIL: агентские следы в индексе:"; echo "$TRACES"; FAIL=1; fi
[ "$FAIL" -eq 0 ] && echo "OK: хуки и чистота в порядке"
exit "$FAIL"
