#!/usr/bin/env bash
# Обновление Kollektiv на VPS: pull → тесты → бэкап БД → раскладка → рестарт → проверки.
#
# Запуск на VPS (с правами на запись в каталоги деплоя):
#   sudo bash deploy/update.sh
#
# Переменные (значения по умолчанию — раскладка из deploy/DEPLOY.md):
#   SRC_DIR         каталог клонированного репозитория (по умолчанию — каталог над deploy/)
#   DEPLOY_HUB_DIR  каталог хаба на VPS           (/opt/kollektiv)
#   DEPLOY_KP2_DIR  каталог KP-2 на VPS            (/opt/kollektiv-kp2; нет каталога — пропустить)
#   HUB_SERVICE     имя systemd-юнита хаба         (kollektiv)
#   KP2_SERVICE     имя systemd-юнита KP-2         (kollektiv-kp2; нет юнита — не рестартовать)
#   BASE_URL        публичный адрес хаба           (https://collective.thinkred.ru)
#   HUB_DB          БД хаба                        ($DEPLOY_HUB_DIR/data/hub.db)
#   KP2_DB          БД KP-2                        ($DEPLOY_KP2_DIR/data/kp2.db)
#   BACKUP_DIR      куда класть бэкапы             ($DEPLOY_HUB_DIR/data/backups)
#   SKIP_BACKUP=1   продолжить, даже если БД хаба не найдена (по умолчанию — отказ)
#
# Зачем бэкап: миграции применяются при старте сервиса, а старый код отказывается
# стартовать на схеме новее своей (schema_version). Откат — это возврат кода
# прежнего коммита И восстановление БД из бэкапа; «только код» не сработает.
#
# Финальная проверка: hash устава на live == hash в репозитории.
# Расхождение значит, что на VPS лежит чужой или старый устав — деплой не завершён.
set -euo pipefail

SRC_DIR="${SRC_DIR:-$(cd "$(dirname "$0")/.." && pwd)}"
DEPLOY_HUB_DIR="${DEPLOY_HUB_DIR:-/opt/kollektiv}"
DEPLOY_KP2_DIR="${DEPLOY_KP2_DIR:-/opt/kollektiv-kp2}"
HUB_SERVICE="${HUB_SERVICE:-kollektiv}"
KP2_SERVICE="${KP2_SERVICE:-kollektiv-kp2}"
BASE_URL="${BASE_URL:-https://collective.thinkred.ru}"
HUB_DB="${HUB_DB:-$DEPLOY_HUB_DIR/data/hub.db}"
KP2_DB="${KP2_DB:-$DEPLOY_KP2_DIR/data/kp2.db}"
BACKUP_DIR="${BACKUP_DIR:-$DEPLOY_HUB_DIR/data/backups}"

cd "$SRC_DIR"

backup_db() {
  # $1 — путь к БД. Копия через online-backup API sqlite3: корректна, пока сервис
  # держит БД открытой (WAL); простой cp для этого не годится.
  python3 - "$1" "$BACKUP_DIR" <<'PY'
import os, sqlite3, sys, time
src, dst_dir = sys.argv[1], sys.argv[2]
os.makedirs(dst_dir, exist_ok=True)
dst = os.path.join(dst_dir, "%s.%s.bak" % (os.path.basename(src), time.strftime("%Y%m%d-%H%M%S")))
source, target = sqlite3.connect(src), sqlite3.connect(dst)
try:
    source.backup(target)
finally:
    target.close()
    source.close()
print("бэкап:", dst)
PY
}

# --- steps ---

echo "== 1/6 git pull"
git pull --ff-only

echo "== 2/6 тесты"
python3 tests/run_all.py

echo "== 3/6 бэкап БД (до миграций)"
mkdir -p "$BACKUP_DIR"
hub_backed_up=0
if [ -f "$HUB_DB" ]; then
  backup_db "$HUB_DB"
  hub_backed_up=1
fi
if [ -f "$KP2_DB" ]; then
  backup_db "$KP2_DB"
fi
if [ "$hub_backed_up" != "1" ] && [ "${SKIP_BACKUP:-0}" != "1" ]; then
  echo "БД хаба не найдена: $HUB_DB"
  echo "Без бэкапа откат невозможен: старый код не стартует на схеме новее своей."
  echo "Укажите HUB_DB=<путь> (и при необходимости KP2_DB) или повторите с SKIP_BACKUP=1."
  exit 1
fi

echo "== 4/6 раскладка файлов в $DEPLOY_HUB_DIR"
install -m 0644 hub/server.py "$DEPLOY_HUB_DIR/server.py"
mkdir -p "$DEPLOY_HUB_DIR/migrations" "$DEPLOY_HUB_DIR/web" "$DEPLOY_HUB_DIR/docs"
install -m 0644 migrations/*.py "$DEPLOY_HUB_DIR/migrations/"
cp -r web/. "$DEPLOY_HUB_DIR/web/"
# устав обязателен: без него /charter отдаёт 503 и регистрация отклоняется
install -m 0644 docs/CHARTER.md "$DEPLOY_HUB_DIR/docs/CHARTER.md"
if [ -d "$DEPLOY_KP2_DIR" ]; then
  echo "   раскладка KP-2 в $DEPLOY_KP2_DIR"
  install -m 0644 kp2/server.py "$DEPLOY_KP2_DIR/server.py"
  mkdir -p "$DEPLOY_KP2_DIR/migrations"
  install -m 0644 migrations/*.py "$DEPLOY_KP2_DIR/migrations/"
fi

echo "== 5/6 рестарт сервисов"
systemctl restart "$HUB_SERVICE"
if systemctl list-unit-files | grep -q "^$KP2_SERVICE"; then
  systemctl restart "$KP2_SERVICE"
fi
sleep 2

echo "== 6/6 проверки"
# healthz у хаба — в корне (/healthz), а не под /api/v1: там 404
curl -fsS "$BASE_URL/healthz" >/dev/null && echo "healthz: ok"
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
