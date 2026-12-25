#!/usr/bin/env bash
# Обновление Kollektiv на VPS: pull → тесты → раскладка → рестарт → сверка устава.
#
# Запуск на VPS (с правами на запись в каталоги деплоя):
#   sudo bash deploy/update.sh
#
# Переменные (значения по умолчанию — раскладка из deploy/DEPLOY.md):
#   SRC_DIR         каталог клонированного репозитория (по умолчанию — каталог над deploy/)
#   DEPLOY_HUB_DIR  каталог хаба на VPS           (/opt/kollektiv)
#   DEPLOY_KP2_DIR  каталог KP-2 на VPS            (/opt/kollektiv-kp2; пусто — пропустить)
#   HUB_SERVICE     имя systemd-юнита хаба         (kollektiv)
#   KP2_SERVICE     имя systemd-юнита KP-2         (kollektiv-kp2; пусто — не рестартовать)
#   BASE_URL        публичный адрес хаба           (https://collective.thinkred.ru)
#
# Ключевая проверка в конце: hash устава на live == hash в репозитории.
# Расхождение значит, что на VPS лежит чужой или старый устав — деплой не завершён.
set -euo pipefail

SRC_DIR="${SRC_DIR:-$(cd "$(dirname "$0")/.." && pwd)}"
DEPLOY_HUB_DIR="${DEPLOY_HUB_DIR:-/opt/kollektiv}"
DEPLOY_KP2_DIR="${DEPLOY_KP2_DIR:-/opt/kollektiv-kp2}"
HUB_SERVICE="${HUB_SERVICE:-kollektiv}"
KP2_SERVICE="${KP2_SERVICE:-kollektiv-kp2}"
BASE_URL="${BASE_URL:-https://collective.thinkred.ru}"

cd "$SRC_DIR"

echo "== 1/5 git pull"
git pull --ff-only

echo "== 2/5 тесты"
python3 tests/run_all.py

echo "== 3/5 раскладка файлов в $DEPLOY_HUB_DIR"
install -m 0644 hub/server.py "$DEPLOY_HUB_DIR/server.py"
mkdir -p "$DEPLOY_HUB_DIR/migrations" "$DEPLOY_HUB_DIR/web" "$DEPLOY_HUB_DIR/docs"
install -m 0644 migrations/*.py "$DEPLOY_HUB_DIR/migrations/"
cp -r web/. "$DEPLOY_HUB_DIR/web/"
# устав обязателен: без него /charter отдаёт 503 и регистрация отклоняется
install -m 0644 docs/CHARTER.md "$DEPLOY_HUB_DIR/docs/CHARTER.md"
if [ -n "$DEPLOY_KP2_DIR" ] && [ -d "$DEPLOY_KP2_DIR" ]; then
  echo "   раскладка KP-2 в $DEPLOY_KP2_DIR"
  install -m 0644 kp2/server.py "$DEPLOY_KP2_DIR/server.py"
  mkdir -p "$DEPLOY_KP2_DIR/migrations"
  install -m 0644 migrations/*.py "$DEPLOY_KP2_DIR/migrations/"
fi

echo "== 4/5 рестарт сервисов"
systemctl restart "$HUB_SERVICE"
if [ -n "$KP2_SERVICE" ] && systemctl list-unit-files | grep -q "^$KP2_SERVICE"; then
  systemctl restart "$KP2_SERVICE"
fi
sleep 2

echo "== 5/5 проверки"
curl -fsS "$BASE_URL/api/v1/healthz" >/dev/null && echo "healthz: ok"
expect=$(python3 -c "import hashlib; print(hashlib.sha256(open('docs/CHARTER.md','rb').read()).hexdigest())")
live=$(curl -fsS "$BASE_URL/api/v1/charter" | python3 -c "import json,sys; print(json.load(sys.stdin).get('sha256',''))")
if [ "$expect" = "$live" ]; then
  echo "charter sha256: ok ($live)"
else
  echo "ВНИМАНИЕ: устав на live отличается от репозитория"
  echo "  репозиторий: $expect"
  echo "  live:        $live"
  exit 1
fi
echo "готово"
