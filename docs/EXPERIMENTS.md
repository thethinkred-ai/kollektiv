# Эксперименты (P4-2)

Изменение проверяется на **изолированной копии БД** до прода: `scripts/experiment.py` (stdlib only).

## Что делает скрипт

1. Считает `sha256` исходной БД.
2. Делает копию через `sqlite3.backup()` с **read-only** подключением к источнику (`file:...?mode=ro`;
   фолбэк `PRAGMA query_only=ON`). Источник не изменяется — sha до/после совпадает (`source_unchanged`).
3. Снимает метрики по копии: `<table>.total` и `<table>.<status>` для всех таблиц KP-2/KP-1.
4. Сравнивает с `--baseline` (JSON предыдущего прогона): `diff` = `{metric: {before, after, delta, direction}}`;
   отсутствующий статус = 0.
5. Прогоняет сценарный набор (`--scenarios`, через запятую) — сценарии запускаются как отдельные процессы
   на собственных временных БД; фиксируются `rc`, `pass`, `fail`, `seconds`.
6. Проверяет предсказание: `--predicted "текст"` + `--expect '{"metric":{"op":">=","value":N}}'`
   (ops: `>= <= == != > <`) → `prediction.checks[{metric, op, value, fact, ok}]`, `confirmed`, `verdict`.
7. Пишет результат `--out/experiment-<ts>.json` и печатает сводку. `experiment_ref` = `exp:<ts>:<sha12>`
   → его же указывают в `POST /api/v2/admin/improvements/{id}/transition {to:"tested", experiment_ref: ...}`.

## Коды выхода

| Код | Значение |
|---|---|
| 0 | ок: source не изменён, сценарии зелёные, предсказание подтверждено (или не задано) |
| 2 | предсказание **опровергнуто** (`confirmed: false`) |
| 1 | ошибка: source изменился, сценарий упал, неверный `--expect`/`--baseline` |

## Примеры

```bash
# снимок прод-БД и baseline
python scripts/experiment.py --db /opt/kollektiv/data/kp2.db --out ./outputs/exp --note baseline

# сравнение изменённой ветки с baseline + сценарии + предсказание
python scripts/experiment.py --db ./kp2-next.db --out ./outputs/exp \
  --baseline ./outputs/exp/experiment-<ts>.json \
  --scenarios tests/test_scenarios.py,tests/test_kp2_negatives.py \
  --predicted "blockers.escalated не вырастет" \
  --expect '{"blockers.escalated": {"op": "<=", "value": 5}}'
```

## Правила (AHE G-1)

- **Сценарии не меняются в том же коммите**, что и изменение (запрет «подгонки сценариев» под результат).
- Вывод — числом/сценарием (`fact`, `delta`, `pass/fail`), а не «стало лучше».
- `predicted_outcome` предложения (`P4-1`) фиксируется **до** эксперимента; `confirmed/refuted` — после.
- Прод-БД в эксперименте только читается; запись — только в копию (`--keep-copy` для разбора).
- БД в WAL-режиме: копировать только `sqlite3.backup()`, не `cp` (иначе теряются данные `-wal`).

## Тест

`tests/test_experiment.py` (13 проверок): sha до/после, `experiment_ref`, снимок метрик, baseline diff
(без изменений / с delta), предсказание confirmed (rc 0) и refuted (rc 2), сценарный прогон, `--keep-copy`.
