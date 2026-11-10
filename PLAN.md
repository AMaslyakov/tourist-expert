# План доработки «Консультант по путешествиям»

Согласованные решения:
1. Правила → **YAML**.
2. Анкета → **мастер по шагам**.
3. Тулинг → **импорт-скрипты** (парсинг сторонних сайтов в YAML-черновики).
4. Акцент → **качество БЗ** (валидация базы знаний).
5. Заключение отчёта (`docs/reports/report.typ`) → **расширенный YAML** для рекомендаций.

## 1. Рефакторинг правил: Python DSL → YAML

Текущее состояние: `app/rules.py` (~1939 строк), связка
`@_register_rule(name, priority, recommendation, conditions)` + `@Rule` +
`ConditionSpec`, `salience = priority`, 67 правил + `default-recommendation`.

- `knowledge/rules/*.yaml` — по одному файлу на группу
  (beach, family, business, health, culture, active, winter, ...).
- Схема правила: `name, priority, recommendation, conditions[] {slot, op, value}`.
- Загрузчик `rules_loader.py`: `load_rules() → list[RuleMetadata]` + валидация
  (уникальность `name`/`priority`, допустимые `slot` из `TRAVEL_FACTS`,
  операторы `eq/lt/lte/gt/gte`).
- Генератор experta-правил из YAML в `TravelRuleEngine` (динамическое
  построение `@Rule`), сохранить API `evaluate()/backward()` без изменений.
- Миграция: скрипт `tools/export_rules_to_yaml.py` — выгрузить существующие
  67 правил из `_collect_rule_metadata()` в YAML, затем удалить ручной код.
- Тесты: снапшот-тест «YAML → те же matched/selected, что сейчас»
  на типовых профилях.

## 2. Интерфейс: мастер по шагам

Текущее состояние: `TRAVEL_FACTS → LandingForm`, одна длинная форма
на 9 слотов (`season`, `hobby`, `budget_rub`, `trip_days`, `climate`,
`travel_type`, `companions`, `service_level`, `visa_mode`, `insurance`) + `notes`.

Шаги мастера (4 блока из отчёта):
- Шаг 1 «Контекст»: `season, climate, visa_mode`.
- Шаг 2 «Мотивация»: `travel_type, hobby`.
- Шаг 3 «Ресурсы»: `budget_rub, trip_days, service_level`.
- Шаг 4 «Компания и безопасность»: `companions, insurance` + подтверждение.
- Прогресс-бар, кнопки Назад/Далее, черновик в сессии Flask
  (без сохранения в `consultation/` до финала).
- На финале — превью «что повлияет на вывод» (подсветка ключевых слотов).
- Отдельно исправить рассинхрон из отчёта: значение `hobby=dance` есть
  в правиле `dance-culture-festival`, но нет в форме — добавить choice.

## 3. Тулинг импорта + документация

Текущее состояние: реестр `TRAVEL_FACTS` в `knowledge.py`,
`README.md` (114 строк, плоский), `docs/` — 15 несвязанных md.

- `tools/importers/`:
  - `ostrovok.py`, `turscanner.py`, `tripster.py` — парсинг открытых
    данных/выгрузок в черновики YAML (`status: draft`, поле `source_url`).
  - `validate_rules.py` — проверка схемы + прогон через `evaluate()`
    на синтетических профилях.
  - Ревью: черновик → `approved` только после ручного подтверждения,
    сырые данные сторонних сайтов в прод не попадают.
- Документация:
  - `README.md` сократить до обзора + ссылки: `docs/quickstart.md`,
    `docs/rules-format.md`, `docs/importers.md`, `docs/explain.md`,
    `docs/architecture.md`.
  - `docs/rules-format.md` — спецификация YAML-правила (пример + таблица операторов).
  - Существующие md разложить по разделам, добавить индекс `docs/README.md`.

## 4. Качество базы знаний (приоритет)

- `tools/check_kb.py`:
  - дубликаты левой части с разными рекомендациями (прямые конфликты);
  - недостижимые правила (значения вне `TRAVEL_FACTS`, как `dance` до фикса);
  - «теневое» покрытие (правило, полностью перекрытое более приоритетным);
  - непокрытые комбинации `travel_type` (кроме fallback).
- Покрытие тестами: минимум 1 тест на слой приоритетов
  (340–309 / 305–270 / 260–243 + общие `*-general`).
- Отчёт `docs/kb-quality.md` — результат прогона чекера.

## 5. Заключение отчёта: расширенный YAML

Предложение из `docs/reports/report.typ` (раздел «Заключение»):
рекомендации сейчас общие, без конкретных туров; предлагается вид объектов
(путёвка/тур/экскурсия) + интеграция по API.

Выбранный объём — расширенный YAML без живого API:

```yaml
recommendation:
  text: "..."
  kind: tour | package | excursion
  destination: "..."
  price_from: 120000
  duration_days: 7
  source_url: "..."
```

- Обратная совместимость: `text` = текущая строка, новые поля опциональны.
- `/test`-страница и карточка результата показывают структурированные поля, если есть.
- API-интеграция откладывается: сначала поле `source_url` + адаптер-заглушка
  `tools/providers/base.py`.

## Порядок выполнения

1. Экспорт правил в YAML + загрузчик (шаг 1).
2. Чекер качества БЗ (шаг 4) — сразу ловит регрессии миграции.
3. Мастер-анкета (шаг 2) + фикс `dance`.
4. Импорт-скрипты + реорганизация docs (шаг 3).
5. Расширение схемы YAML объектами рекомендаций (шаг 5).
