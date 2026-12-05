# Архитектура «Консультанта по путешествиям»

Документ описывает фактическое устройство учебного прототипа продукционной экспертной системы.
Источник истины — код в `app/`; при расхождении документа и кода верен код.

## 1. Назначение и границы

Система проводит одну консультацию за один запрос: принимает параметры поездки, прогоняет их через
базу продукционных правил, выбирает рекомендацию, объясняет выбор прямым и обратным выводом и
записывает результат в JSON.

Границы прототипа:

- это учебный проект; продуктового развёртывания, требований к отказоустойчивости и масштабированию нет;
- базы данных нет: единственное хранилище — JSON-файлы в каталоге `consultation/`;
- ролей, регистрации и авторизации нет, все маршруты доступны без входа;
- интеграций с туроператорами и каталогами туров нет: рекомендация формируется только из правил;
- администрирование ограничено служебным маршрутом `/test` (раздел 6).

Установка и запуск — [README.md](../README.md), пользовательский сценарий — [user-guide.md](user-guide.md),
правила и качество базы — [rules.md](rules.md).

## 2. Стек и точка сборки

| Компонент | Версия | Роль в прототипе |
| --- | --- | --- |
| Flask | 3.1.3 | приложение, маршруты, шаблоны |
| Flask-WTF | 1.2.2 | `FlaskForm`, `CSRFProtect`, валидаторы |
| experta | 1.9.4 | продукционный движок прямого вывода |
| PyYAML | 6.0.3 | чтение YAML-правил в `app/rules_loader.py`; к приложению не подключено |

`create_app()` в `app/__init__.py` создаёт `Flask` (`DEBUG = False`, `WTF_CSRF_ENABLED = True`), берёт
`SECRET_KEY` из окружения или подставляет `dev-local-secret`, подключает `CSRFProtect`, создаёт движок
`init_rule_engine(app)` в `app.extensions["expert_engine"]`, создаёт каталог `consultation/`, заводит
`threading.Lock()` (`evaluation_lock`: прямой вывод сбрасывает состояние общего движка) и регистрирует
четыре маршрута. Точка входа — `app/__main__.py` (`python -m app`, `app.run(host="127.0.0.1", port=5000)`),
собственной логики в нём нет.

## 3. Карта модулей `app/`

| Модуль | За что отвечает |
| --- | --- |
| `__init__.py` | фабрика `create_app()`, конфигурация Flask, CSRF, инициализация движка, четыре маршрута, сборка payload консультации и сохранение |
| `__main__.py` | запуск `app.run(host="127.0.0.1", port=5000)` |
| `knowledge.py` | схема знаний: `FactSpec`, `ValidatorSpec`, `ConditionSpec`, `TRAVEL_FACTS`, `DEFAULT_RECOMMENDATION` |
| `form_factory.py` | сборка WTForms-класса из схемы (`build_form_class`), словаря фактов (`build_fact_payload`) и payload для JSON (`build_session_payload`) |
| `forms.py` | фасад над фабрикой: `LandingForm`, `VISIBLE_FORM_FIELDS`, `SUBMIT_FIELD_NAME`, `get_evaluation_input()`, `get_session_input()` |
| `rules.py` | база правил `_CodeTravelExpertEngine` (67 правил), `RuleMetadata`, `_register_rule`, `TravelRuleEngine.evaluate()`/`backward()`, `EvaluationResult`/`BackwardResult`, `build_engine_from_metadata()` |
| `rules_loader.py` | чтение и валидация YAML-правил (`load_rules`, `validate_rules`); приложением не вызывается |
| `session_store.py` | каталог `consultation/` и запись JSON консультации |
| `prototype_testing.py` | сценарии `PROTOTYPE_SCENARIOS`, контекст `/test`, тексты шагов |
| `experta_compat.py` | `patch_experta_compat()`: возвращает в `collections` алиасы (`Mapping`, `Sequence` и др.), удалённые в Python 3.10+ и нужные `experta` |
| `templates/index.html` | форма консультации и карточка рекомендации |
| `templates/test.html` | страница прототипного тестирования |
| `static/images/recommendation-cover.svg` | иллюстрация карточки рекомендации |

`patch_experta_compat()` вызывается в `rules.py` до `import experta`: зависимости движка до сих пор
берут `Mapping`, `Sequence` и другие алиасы из `collections`, а в Python 3.10+ их там нет.

## 4. Поток обработки запроса

```text
TRAVEL_FACTS (knowledge.py) → LandingForm (form_factory.py → forms.py)
  → get_evaluation_input(form)                    10 фактов
  → TravelRuleEngine.evaluate(..., explain=True)  прямой вывод
  → _recommendation_extra(engine, selected_rule)
  → TravelRuleEngine.backward(goal="*", ...)      обратный вывод
  → save_consultation_session(payload)            consultation/*.json
  → render_template("index.html")
```

Шаги обработки `POST /`:

1. `index()` создаёт `LandingForm(data=session.get("draft", {}))` — поля берутся из черновика, если он
   сохранён в сессии.
2. `form.validate_on_submit()` проверяет CSRF и валидаторы полей.
3. `get_evaluation_input(form)` (`forms.py` → `build_fact_payload`) собирает словарь по `fact_slot`-полям
   `TRAVEL_FACTS`: `str` для `select`, `int` для `integer`.
4. Под `evaluation_lock` вызывается `engine.evaluate(evaluation_input, explain=True)`: `_normalize_facts()`
   оставляет слоты из `TRAVEL_FACTS`, отбрасывает `None` и `""`, приводит `integer` к `int`; далее
   `reset_runtime_state()`, `reset()`, `declare(TravelInput(**normalized))`, `run()`; каждое сработавшее
   правило вызывает `register_match(name)`, который пополняет `matched_rules` и при
   `priority > selected_priority` заменяет `selected_rule`; `_build_forward_steps()` собирает трассировку
   и возвращается `EvaluationResult`.
5. `_recommendation_extra()` превращает `Recommendation` выбранного правила в словарь без поля `text` и без
   `None`-значений, либо даёт `None`. Ни одно из 67 кодовых правил не задаёт `recommendation_extra`, поэтому
   результат в текущей базе всегда `None`.
6. `engine.backward(goal="*", known_facts=evaluation_input, explain=True)` строит доказательство по тем же
   метаданным и возвращает `BackwardResult`.
7. `save_consultation_session()` пишет JSON (раздел 8), затем `session.pop("draft", None)` очищает черновик.
8. `index.html` получает `recommendation_text` (`recommendation_extra` тоже передаётся, но шаблон его не
   выводит): при наличии текста рисуется карточка рекомендации, иначе — форма с ошибками.

Обратный вывод не влияет на текст рекомендации: он идёт после прямого и нужен только для объяснения и записи в файл.

## 5. Маршруты

| Путь | Методы | Назначение |
| --- | --- | --- |
| `/` | GET, POST | основная форма; POST валидирует данные, выбирает рекомендацию и сохраняет консультацию |
| `/draft` | GET, POST | черновик в сессии: GET отдаёт текущий, POST пофайлово валидирует и обновляет |
| `/draft/preview` | GET | предпросмотр: какие правила совпадают с текущим черновиком |
| `/test` | GET | прототипное тестирование; при `run_tests=1` выполняет демонстрационные сценарии |

- `/draft` принимает JSON или form-data. Каждое переданное поле проверяется валидатором `LandingForm`
  (`meta={"csrf": False}`, `field.validate(form)`); ошибки возвращаются как `{"draft": ..., "errors": {...}}`
  с кодом 400. Пустая строка или `None` удаляет поле из черновика. Черновик живёт в подписанной cookie
  Flask-сессии, а не в `consultation/`.
- `/draft/preview` строит факты из черновика, отбрасывает пустые значения и отдаёт `filled_slots` и
  `matched_rules` без `default-recommendation`; при недоступном движке — код 503.
- `CSRFProtect` подключён глобально и исключений не имеет: POST `/draft` тоже требует CSRF-токен.
  `meta={"csrf": False}` отключает только CSRF-поле WTForms, но не защиту маршрута. `/test` консультаций
  не создаёт и сессию не меняет.

Если [README.md](../README.md) перечисляет меньше маршрутов, источник истины — `app/__init__.py` и таблица выше.

## 6. Страница `/test`

Служебная демонстрация того, как движок приходит к рекомендации: видны исходные факты, совпавшие правила,
выбранное правило, цепочки шагов и время работы.

- `GET /test` без параметра — экран ожидания: превью двух сценариев из `get_prototype_scenario_previews()`
  и кнопка, отправляющая GET с `run_tests=1`;
- `GET /test?run_tests=1` — выполняет `build_prototype_testing_context(engine)` под `evaluation_lock`;
- если в `app.extensions["expert_engine"]` лежит не `TravelRuleEngine`, шаблон получает `engine_error=True`
  и показывает ошибку инициализации;
- счётчик «База знаний: N правил без fallback-правила» — `engine.rules_count()`, то есть
  `len(rule_metadata) - 1` (67).

Что показывает страница при `run_tests=1`:

1. пороги «не менее 51 шага» (`MIN_TRACE_STEPS = 51`) и «не менее 2 проходов» (`MIN_TRACE_PASSES = 2`) —
   учебный критерий, а не ограничение движка;
2. блок «Прямой вывод» по каждому сценарию: факты, `selected_rule` с приоритетом, текст рекомендации, число
   шагов и проходов, время, список совпавших правил и полная цепочка шагов с текстовыми пояснениями;
3. блок «Обратный вывод» по каждому сценарию: цель (`*`), подтверждённая гипотеза, рекомендация, число шагов
   и проходов, время, список доказанных правил и цепочка шагов с указанием глубины;
4. блок «Производительность»: время каждого сценария в обоих режимах, средние значения и вывод о том,
   какой вывод быстрее.

| Слаг | Заголовок | Факты | Цель |
| --- | --- | --- | --- |
| `premium-relax` | Пример 1. Летний премиальный отдых для пары | `summer`, `museum`, 150000, 10 дней, `warm`, `relax`, `couple`, `premium`, `visa_ready`, `yes` | `*` |
| `winter-active` | Пример 2. Зимний активный тур для компании друзей | `winter`, `hiking`, 120000, 8 дней, `cold`, `active`, `friends`, `standard`, `visa_ready`, `yes` | `*` |

Границы страницы:

- это не пользовательский путь: обычная консультация получается на `/`, формы поездки на `/test` нет;
- это не каталог туров и не источник рекомендаций для пользователя, а демонстрация механизма вывода;
- свои сценарии через интерфейс добавить нельзя — они заданы в `PROTOTYPE_SCENARIOS`;
- дерево `proof` на странице не выводится, показывается линейная трассировка; `proof` попадает только
  в JSON консультации, сохранённой на `/`;
- авторизации нет, поэтому страница доступна любому, кто открыл приложение.

## 7. Explain: прямой и обратный вывод

### 7.1 Прямой вывод

`evaluate(facts, explain=False)` возвращает строку рекомендации, при `explain=True` — `EvaluationResult`:

| Поле | Содержимое |
| --- | --- |
| `recommendation` | текст рекомендации выбранного правила (или значения по умолчанию) |
| `matched_rules` | имена сработавших правил в порядке срабатывания |
| `selected_rule` | правило с максимальным приоритетом |
| `elapsed_ms` | время вывода с округлением до 0.001 мс |
| `passes` | константа `3` |
| `steps` | кортеж шагов трассировки |

`passes = 3` — разметка трассировки (1 — декларация фактов, 2 — проверка правил, 3 — разрешение конфликта),
а не число итераций `experta`. Коды шагов: `declare-facts`, `select-candidates`, `inspect-rule`,
`check-condition`, `rule-matched`, `rule-rejected`, `resolve-conflict`, `select-rule`, `fallback-default`.
У шага есть `pass`; у проверок условий — `slot`, `operator`, `expected`, `actual`, `matched`; у
`rule-matched` — `fired` и `selected`.

### 7.2 Обратный вывод

`backward(goal=..., known_facts=..., explain=True)` возвращает `BackwardResult`, при `explain=False` — `bool`.
Он реализован вручную поверх метаданных `RuleMetadata`; `experta` в нём не участвует.

- `goal="*"` — перебрать все правила по убыванию приоритета, доказать все с выполненными условиями и взять
  первое доказанное как итоговое;
- `goal=<имя>` — доказать одно правило; неизвестное имя даёт шаг `goal-not-found` и `achieved=False`.

Порядок шагов: `prove-goal` → `select-rules` → для кандидата `try-rule` → по каждому условию
`prove-condition` → `condition-from-facts` или `condition-failed` → `rule-proved` или `rule-failed` →
`goal-proved` или `goal-failed`. Если не доказано ни одно правило и цель равна `"*"` или
`default-recommendation`, срабатывает `fallback-default`. Для цели-имени перебор прекращается на первом
доказанном правиле, а при `"*"` остальные доказанные правила помечаются шагом `candidate-also-matched`.

Содержимое результата:

- `steps` — линейная цепочка; у шага есть `pass` (глубина + 1), `depth`, `step` и поля `rule`, `priority`,
  `slot`, `operator`, `expected`, `actual`, `selected_rule`, `candidates`;
- `proof` — дерево: `{"type": "goal", "goal", "achieved", "selected_rule", "matched_rules", "candidates"}`;
  кандидат — `{"type": "rule", "rule", "priority", "achieved", "conditions"}`; условие —
  `{"type": "condition", "rule", "slot", "operator", "expected", "actual", "achieved", "source": "facts"}`,
  для отсутствующего факта добавляется `reason: "missing-fact"`;
- `passes` — максимум `pass` по шагам (для обычного разбора 3), `matched_rules` и `recommendation` —
  доказанные правила и текст выбранного.

Зачем нужен второй вывод: прямой отвечает «что выбрано», обратный — «почему это доказуемо из фактов».
Расхождение `selected_rule` между режимами сигнализирует о проблеме в метаданных, например о дубликате приоритета.

| Место | Что показывает |
| --- | --- |
| `/` | только текст рекомендации; explain-блоки не выводятся |
| `/test?run_tests=1` | обе цепочки, совпавшие и доказанные правила, приоритеты, число шагов и проходов, время |
| `consultation/*.json` | `explain.forward` и `explain.backward` целиком, включая `steps` и `proof` |

## 8. Сохранение консультаций

- каталог `consultation/` в корне проекта (путь считается от `Path(__file__).parent.parent` в
  `session_store.py`); создаётся при сборке приложения и повторно при каждом сохранении;
- файл создаётся только при успешном `POST /`, когда форма прошла валидацию и получен `EvaluationResult`;
  GET `/`, `/test`, `/draft` и `/draft/preview` файлов не создают;
- имя: `consultation_<UTC %Y%m%d_%H%M%S_%f>_<8 hex из uuid4>.json`, например
  `consultation_20260328_101500_123456_a1b2c3d4.json`;
- запись: `json.dumps(..., ensure_ascii=False, indent=2)` в UTF-8.

```json
{
  "created_at_utc": "2026-03-28T10:15:00.123456+00:00",
  "input": {"season": "summer", "hobby": "museum", "budget_rub": 150000, "trip_days": 10,
            "climate": "warm", "travel_type": "relax", "companions": "couple",
            "service_level": "premium", "visa_mode": "visa_ready", "insurance": "yes", "notes": ""},
  "recommendation": "Пляжный отдых в теплой стране с повышенным уровнем комфорта: ...",
  "recommendation_extra": null,
  "explain": {
    "forward": {
      "matched_rules": ["warm-relax-premium", "..."],
      "selected_rule": "warm-relax-premium",
      "elapsed_ms": 1.234,
      "passes": 3,
      "steps": [{"pass": 1, "step": "declare-facts", "facts": {}}]
    },
    "backward": {
      "goal": "*",
      "achieved": true,
      "selected_rule": "warm-relax-premium",
      "matched_rules": ["warm-relax-premium", "..."],
      "recommendation": "Пляжный отдых в теплой стране ...",
      "elapsed_ms": 0.456,
      "passes": 3,
      "steps": [{"pass": 1, "depth": 0, "step": "prove-goal", "goal": "*"}],
      "proof": {"type": "goal", "goal": "*", "achieved": true,
                "selected_rule": "warm-relax-premium",
                "candidates": [{"type": "rule", "rule": "warm-relax-premium", "priority": 340,
                                "achieved": true, "conditions": [...]}]}
    }
  }
}
```

- `created_at_utc` — `datetime.now(timezone.utc).isoformat()`;
- `input` — значения всех полей сессии (включая `notes`); числа целые, пустые значения — пустые строки;
- `recommendation_extra` — `null` либо объект из непустых подполей `kind`, `destination`, `price_from`,
  `duration_days`, `source_url`; `text` в него не попадает, оно уже в `recommendation`. Для кодовых правил
  всегда `null`, и `save_consultation_session()` подставляет `null`, если ключ не передан;
- `explain.*` — данные разделов 7.1 и 7.2.

Индекса, ротации, срока хранения и интерфейса истории нет: файлы накапливаются, читать их можно только с диска.

## 9. Ограничения и известные особенности

1. **Нет базы данных.** История — плоские JSON-файлы; выборок и отчётов по ним приложение не делает.
2. **Нет авторизации и ролей.** Пользовательский и служебный маршруты доступны без входа, `/test` ничем
   не отделён от `/`.
3. **Ключ разработки.** Без переменной окружения `SECRET_KEY` используется `dev-local-secret` — публично
   известное значение; им подписана cookie сессии, поэтому подделка черновика возможна. Для локального
   прототипа это допустимо, для общего использования не годится.
4. **Один общий движок.** `TravelRuleEngine` живёт в `app.extensions`, а `evaluate()` сбрасывает его
   состояние, поэтому вызовы сериализованы `threading.Lock`; блокировка действует внутри процесса и не
   межпроцессная.
5. **Дубликат приоритета 310.** Приоритет 310 делят `active-short-budget` и `mixed-family-culture`.
   `validate_rules()` запрещает дубли приоритетов, но для кодового движка не вызывается, поэтому дубликат
   не обнаруживается. При равенстве приоритетов `register_match()` сравнивает строго (`>`), и побеждает
   правило, сработавшее первым, то есть выбор зависит от порядка срабатывания правил в `experta`.
6. **YAML-каркас не подключён.** Загрузчик, валидация и фабрика движка из метаданных реализованы и покрыты
   тестом, но `init_rule_engine()` создаёт `TravelRuleEngine()` с классом по умолчанию
   `_CodeTravelExpertEngine`: приложение берёт правила из кода, переключателя код/YAML нет.
7. **`notes` не участвует в выводе.** Поле сохраняется в `input`, но не имеет `fact_slot` и в правила не
   попадает. **`recommendation_extra` не отображается**: оно передаётся в шаблон, но `index.html` его не выводит.
