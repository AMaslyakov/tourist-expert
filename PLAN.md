# PLAN_BACKEND — бэкенд «Консультант по путешествиям»

## 0. Что делает бэкенд (простыми словами)

Бэкенд готовит инфраструктуру, чтобы правила можно было вынести из Python-кода в YAML.
Сам перенос 67 правил в YAML делает **другая роль (тулинг)** скриптом `tools/export_rules_to_yaml.py`.
Бэкенд только:

1. Описывает формат YAML-правила (схема).
2. Умеет загружать YAML (`rules_loader.py`).
3. Умеет строить experta-правила из YAML с тем же API `evaluate()/backward()`.
4. Создаёт **тестовый** YAML с 2–3 правилами для проверки (не прод!).
5. Добавляет шаблон результата (расширенная рекомендация + черновик мастера на бэкенде).

Фронтенд (мастер по шагам, вёрстка) — не здесь. Документация — не здесь.

## 1. Как правила устроены сейчас

Файл `app/rules.py` (~1939 строк, 67 правил + `default-recommendation`):

```python
@_register_rule(
    name="warm-relax-premium",
    priority=340,
    recommendation="...",
    conditions=(ConditionSpec(slot="climate", op="eq", value="warm"), ...),
)
@Rule(...)
def warm_relax_premium(self): ...
```

Ключевое:
- `RuleMetadata(name, priority, recommendation, conditions)` — метаданные.
- `salience = priority` — приоритет в experta синхронизирован с метаданными.
- `TravelRuleEngine.evaluate(input)` → `EvaluationResult(recommendation, matched_rules, selected_rule, ...)`.
- `TravelRuleEngine.backward(goal, known_facts)` → `BackwardResult(...)`.
- `init_rule_engine(app)` кладёт движок в `app.extensions["expert_engine"]`.
- Слоты берутся из `TRAVEL_FACTS` в `app/knowledge.py`, операторы: `eq/lt/lte/gt/gte`.

API `evaluate()/backward()` после рефакторинга **не должно измениться** — это главный критерий.

## 2. Целевая схема YAML-правила

Один файл на группу: `knowledge/rules/beach.yaml`, `family.yaml`, ... (создаёт тулинг).

Формат одного правила:

```yaml
- name: warm-relax-premium
  priority: 340
  recommendation:
    text: "Тёплый пляжный отдых, премиум-сервис"
    kind: package          # опционально: tour | package | excursion
    destination: "Сочи"    # опционально
    price_from: 120000     # опционально
    duration_days: 7       # опционально
    source_url: "https://..."  # опционально
  conditions:
    - slot: climate
      op: eq
      value: warm
    - slot: travel_type
      op: eq
      value: relax
```

Правила обратной совместимости:
- `recommendation` может быть **строкой** (старый вид) или **объектом** (новый вид).
- Строка `recommendation: "..."` = объект `{text: "..."}`.
- `text` — обязателен в объектном виде, остальные поля опциональны.
- `conditions[]`: `slot` — из `TRAVEL_FACTS`, `op` — `eq/lt/lte/gt/gte`, `value` — `str | int`.

## 3. Тестовый YAML для проверки (создаёт бэкенд)

Прод-миграцию делает тулинг. Бэкенду нужен маленький файл только для тестов,
например `knowledge/rules/_backend_smoke.yaml` (2–3 правила, приоритеты вне прод-диапазона не обязательны, главное — не пересекаться):

```yaml
- name: backend-smoke-warm
  priority: 340
  recommendation:
    text: "Smoke: тёплый отдых"
  conditions:
    - slot: climate
      op: eq
      value: warm

- name: backend-smoke-budget
  priority: 300
  recommendation: "Smoke: бюджетный отдых"
  conditions:
    - slot: budget_rub
      op: lt
      value: 50000
```

Этот файл используется **только** в тестах загрузчика и генератора.
В прод он не попадает (удалить или пометить `status: draft` после проверки, по решению тулинга).

## 4. Пошаговый план разработки

### Шаг 1. Схема + загрузчик `app/rules_loader.py`

Создать новый файл `app/rules_loader.py`:

- `load_rules(path_or_dir) -> list[RuleMetadata]`:
  1. Найти `*.yaml` в `knowledge/rules/` (или прочитать один файл — поддержать оба режима: файл и директория).
  2. Распарсить YAML (PyYAML уже есть? проверить `requirements.txt`, если нет — добавить).
  3. Нормализовать `recommendation`: строка → `Recommendation(text=строка)`; объект → `Recommendation(...)`.
  4. Собрать `ConditionSpec(slot, op, value)` для каждого условия.
  5. Вернуть `list[RuleMetadata]`.
- `validate_rules(metas)`:
  - уникальность `name`;
  - уникальность `priority` (сейчас приоритеты уникальны — сохранить инвариант);
  - `slot` входит в `TRAVEL_FACTS` (слоты = `fact_slot` из `knowledge.py`);
  - `op` из `eq/lt/lte/gt/gte`;
  - `recommendation.text` непустой;
  - числовые слоты (`budget_rub`, `trip_days`) — `value` int для `lt/lte/gt/gte`.
- Ошибки валидации — `ValueError` с понятным текстом: файл, правило, поле.

Критерий готовности: `load_rules()` читает тестовый YAML из раздела 3, `validate_rules()` ловит дубли `name/priority`, левый `slot`, левый `op`.

### Шаг 2. Генератор experta-правил из YAML

В `app/rules.py` (или новом `app/engine_factory.py` — решить по месту, трогать минимум):

- Функция `build_engine_from_metadata(metas: list[RuleMetadata]) -> TravelRuleEngine`:
  1. Создаёт подкласс `_TravelExpertEngine` динамически.
  2. Для каждого `RuleMetadata` строит метод с `@_register_rule(...)` + `@Rule(...)` (условия собираются из `conditions` — `MATCH`/`TEST` по типу слота, как сейчас в ручном коде).
  3. `salience = priority` — сохранить синхронизацию.
  4. `default-recommendation` (priority=-1000) добавляется как сейчас.
- `TravelRuleEngine.evaluate()/backward()` — **не менять сигнатуры и формат `EvaluationResult/BackwardResult`**.
- `init_rule_engine(app)` пока оставляет ручной движок; переключение на YAML — отдельным флагом/шагом после проверки (решение: env `TRAVEL_RULES_SOURCE=yaml|code`, по умолчанию `code` до конца проверки).

Критерий готовности: движок, построенный из тестового YAML, возвращает те же `matched_rules/selected_rule`, что ручной движок с теми же 2–3 правилами.

### Шаг 3. Как проверить вынос правил из кода

Проверка в 3 уровня (от дешёвой к дорогой):

1. **Загрузчик читает тестовый YAML** (однострочник, проект не запускать):
   ```bash
   venv/bin/python -c "from app.rules_loader import load_rules; print(load_rules('knowledge/rules/_backend_smoke.yaml'))"
   ```
2. **Паритет на тестовом YAML**: собрать ручной мини-движок (2–3 правила в коде, только для теста) и YAML-движок из файла раздела 3, прогнать 3–5 профилей (`warm` / `cold`, `budget 30000` / `200000`) — `matched/selected/recommendation.text` должны совпасть.
3. **Снапшот-тест паритета** (точечный, по указанию пользователя):
   ```bash
   venv/bin/python -m unittest tests.test_rules_yaml_parity -v
   ```
   Тест: типовые профили → `evaluate()` на code-движке vs yaml-движке → `assertEqual(matched, selected, recommendation)`.

Полный паритет 67 правил проверяет **тулинг** после `export_rules_to_yaml.py` — бэкенд готовит для этого функцию сравнения (п.2), но сам экспорт не делает.

Критерий готовности шага: уровни 1–2 зелёные на тестовом YAML; уровень 3 написан и ждёт прод-YAML от тулинга.

### Шаг 4. Шаблон результата (бэкенд-часть)

- `Recommendation` — новый dataclass (`text, kind, destination, price_from, duration_days, source_url`), `RuleMetadata.recommendation` остаётся **строкой `text`** для обратной совместимости + отдельное поле `recommendation_extra: dict` (или `Recommendation` целиком — решить, но `EvaluationResult.recommendation: str` не ломать).
- `create_app()` в `app/__init__.py`: передать в `index.html` и `test.html` структурированные поля (`recommendation_text` + `recommendation_extra`), если есть.
- `save_consultation_session()`: дописать `recommendation_extra` в JSON сессии, старый формат не ломать.
- Вёрстка карточки — фронтенд; бэкенд только отдаёт данные.

Критерий готовности: сессия в `consultation/` содержит `recommendation` (строка, как раньше) + `recommendation_extra` (объект или `null`).

### Шаг 5. Черновик мастера (бэкенд-поддержка)

Мастер-шаги рисует фронтенд. Бэкенд:

- Хранение черновика в Flask-сессии (`session["draft"]`) до финала, в `consultation/` писать только на финале.
- Эндпоинт/хелпер превью «что повлияет на вывод» — какие слоты заполнены и какие правила уже match (вызов `evaluate()` на частичных данных, без сохранения).
- Фикс `hobby=dance`: добавить choice — одна строка в `knowledge.py` (согласовать с фронтом, т.к. это и форма тоже).

Критерий готовности: черновик переживает Назад/Далее, финал пишет одну JSON-сессию.

## 5. Порядок выполнения

1. Шаг 1 (загрузчик + валидация) + тестовый YAML из раздела 3.
2. Шаг 2 (генератор) + проверка уровней 1–2 из шага 3.
3. Шаг 4 (шаблон результата).
4. Шаг 5 (черновик + `dance`).
5. Передать тулингу: схема (раздел 2) + `load_rules/validate_rules` + тест паритета → тулинг делает `export_rules_to_yaml.py` и полный паритет 67 правил.

## 6. Что НЕ делает бэкенд

- Не переносит 67 правил (это `tools/export_rules_to_yaml.py`, роль «тулинг»).
- Не рисует мастер и карточку (роль «фронтенд»).
- Не пишет `docs/` (роль «документация»).
- Не запускает проект (`python -m app`, Flask dev-сервер запрещены по AGENTS.md).
