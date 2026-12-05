# Продукционные правила «Консультанта по путешествиям»

Документ описывает действующую базу правил, порядок её изменения и проверки качества.
Источник истины — `app/rules.py`, `app/knowledge.py` и `app/rules_loader.py`.

## 1. Где лежат правила и почему

Сейчас все правила находятся в `app/rules.py` — в классе `_CodeTravelExpertEngine`
(базовый класс `_TravelExpertEngine`). В базе 67 предметных правил и одно резервное
`default-recommendation`.

Такое размещение выбрано потому, что правило — это одновременно два объекта:

1. функция Python с шаблоном `@Rule(TravelInput(...), TEST(...))`, которую исполняет `experta`;
2. метаданные `RuleMetadata` (`name`, `priority`, `recommendation`, `conditions`,
   `recommendation_extra`) для `explain` и обратного вывода.

`experta` принимает только вызываемые объекты, поэтому декларации живут рядом с методами
класса, а декоратор `_register_rule` связывает приоритет с `salience` и складывает метаданные
в реестр. Реестр собирается обходом атрибутов класса (`_collect_rule_metadata`) при создании
движка; отдельного файла со списком правил нет.

## 2. Структура правила

### 2.1 Метаданные `RuleMetadata`

| Поле | Тип | Назначение |
| --- | --- | --- |
| `name` | `str` | стабильный идентификатор правила в `kebab-case`; попадает в `matched_rules`, `selected_rule` и `/test` |
| `priority` | `int` | приоритет выбора; одновременно становится `salience` правила |
| `recommendation` | `str` | текст итоговой рекомендации |
| `conditions` | `tuple[ConditionSpec, ...]` | условия для `explain`, обратного вывода и проверки качества |
| `recommendation_extra` | `Recommendation \| None` | структурированные поля рекомендации; ни одно кодовое правило его не задаёт |

`ConditionSpec` — это `slot`, `op`, `value`; слот обязан быть одним из слотов `TRAVEL_FACTS`.

### 2.2 Структурированная рекомендация `Recommendation`

| Поле | Тип | Смысл |
| --- | --- | --- |
| `text` | `str` | текст рекомендации, совпадает с `recommendation` |
| `kind` | `tour`, `package`, `excursion` или `None` | вид предложения |
| `destination` | `str` или `None` | направление |
| `price_from` | `int` или `None` | цена «от», руб. |
| `duration_days` | `int` или `None` | длительность, дней |
| `source_url` | `str` или `None` | ссылка на источник |

Поля проверяются загрузчиком YAML, но в кодовой базе не заполняются: `recommendation_extra`
всегда `None`, поэтому в JSON консультации это поле всегда `null`.

### 2.3 Пример действующего правила

```python
@_register_rule(
    name="warm-relax-premium",
    priority=340,
    recommendation=(
        "Пляжный отдых в теплой стране с повышенным уровнем комфорта: "
        "например, Мальдивы, Сейшелы, ОАЭ"
    ),
    conditions=(
        ConditionSpec(slot="climate", op="eq", value="warm"),
        ConditionSpec(slot="travel_type", op="eq", value="relax"),
        ConditionSpec(slot="budget_rub", op="gte", value=100000),
    ),
)
@Rule(
    TravelInput(climate="warm", travel_type="relax", budget_rub=MATCH.budget),
    TEST(lambda budget: budget >= 100000),
)
def rule_warm_relax_premium(self, budget: int) -> None:
    self.register_match("warm-relax-premium")
```

Правило только с равенствами обходится без `TEST`: в шаблоне перечисляются те же значения, что
и в `conditions`, например
`@Rule(TravelInput(season="summer", climate="warm", companions="family"))`.

`conditions` и шаблон `@Rule` дублируют друг друга по смыслу: `@Rule` решает, сработает ли
правило в `experta`, а `conditions` описывают то же правило для explain и обратного вывода.
Расхождение между ними не диагностируется автоматически, поэтому менять их нужно вместе.

## 3. Операторы условий и типы значений

| Оператор | Проверка | Пример значения |
| --- | --- | --- |
| `eq` | `fact == value` | `"warm"`, `"family"`, `"yes"` |
| `lt` | `fact < value` | `100000` |
| `lte` | `fact <= value` | `7` |
| `gt` | `fact > value` | `50000` |
| `gte` | `fact >= value` | `100000` |

Правила значений:

- для целочисленных слотов (`budget_rub`, `trip_days`) упорядочивающие операторы требуют
  целое значение: `ConditionSpec(slot="budget_rub", op="gte", value=100000)`;
- для слотов-списков (`season`, `climate`, `travel_type` и др.) значение `eq` — строка из
  вариантов формы: `ConditionSpec(slot="climate", op="eq", value="warm")`;
- для `eq` загрузчик YAML допускает и строку, и целое, поэтому строковое значение на
  целочисленном слоте пройдёт валидацию, но с числом никогда не совпадёт;
- сравнение несовместимых типов не падает: `_apply_operator` ловит `TypeError` и считает
  условие невыполненным;
- если слота нет в фактах, условие не выполнено: в прямом выводе правило не сработает,
  в обратном появится шаг `condition-failed` с `reason: "missing-fact"`.

## 4. Приоритет, `salience` и выбор победителя

- Приоритеты действующих правил лежат в диапазоне 243–340: 66 уникальных значений, причём 310
  занят дважды (см. раздел 8).
- `_register_rule` записывает `priority` в метаданные и одновременно выставляет
  `rule_callable.salience = priority`. Декоратор применён поверх `@Rule`, поэтому любое значение
  `salience`, переданное в `@Rule` вручную, будет перезаписано — задавать его не нужно.
- `register_match(name)` добавляет правило в `matched_rules` и заменяет `selected_rule` только
  при строгом `priority > selected_priority`. Значит, при равных приоритетах побеждает правило,
  сработавшее первым; порядок срабатывания задаёт `experta`, и он не регламентирован.
- Резервное правило `default-recommendation` имеет приоритет `-1000` (`_DEFAULT_RULE_PRIORITY`)
  и объявлено прямо в `_TravelExpertEngine`: `@Rule(TravelInput(), salience=-1000)`, внутри —
  `if self.selected_rule is None`. Оно срабатывает только когда не сработало ни одно предметное
  правило. В `rules_count()` резервное правило не учитывается (`len(rule_metadata) - 1`).
- В обратном выводе резервное правило подключается отдельно: если ни один кандидат не доказан
  и цель равна `"*"` или `default-recommendation`, появляется шаг `fallback-default`.

## 5. Слоты `TRAVEL_FACTS`

Слоты условий берутся из `FactSpec.fact_slot` в `app/knowledge.py`. Их десять:

| Слот | Тип | Допустимые значения или диапазон |
| --- | --- | --- |
| `season` | `select` | `any`, `spring`, `summer`, `autumn`, `winter` |
| `hobby` | `select` | `hiking`, `museum`, `food`, `dance`, `any` |
| `budget_rub` | `integer` | от 1000 |
| `trip_days` | `integer` | от 1 до 60 |
| `climate` | `select` | `any`, `warm`, `mild`, `cold` |
| `travel_type` | `select` | `relax`, `active`, `mixed`, `culture`, `health`, `business`, `eco`, `education` |
| `companions` | `select` | `solo`, `couple`, `family`, `friends` |
| `service_level` | `select` | `economy`, `standard`, `premium` |
| `visa_mode` | `select` | `any`, `visa_free_only`, `visa_ready` |
| `insurance` | `select` | `yes`, `no` |

Два элемента `TRAVEL_FACTS` слотами не являются: `notes` (textarea без `fact_slot`, сохраняется
в `input`, но в выводе не участвует) и `submit` (кнопка, `include_in_session=False`).

Слот условия обязан существовать в этом списке. Иначе правило никогда не сработает: движок
объявляет `TravelInput` только с известными слотами, и условие по несуществующему слоту всегда
ложно. Загрузчик YAML такую ошибку отклоняет (`slot: неизвестный слот`), а в кодовой базе
проверки нет — опечатка в `ConditionSpec.slot` останется незамеченной.

## 6. Как добавить правило в код

1. Придумать `name` в `kebab-case`, которого нет в базе.
2. Выбрать уникальный `priority` в духе существующих (243–340) и не ниже `-1000`; одинаковые
   приоритеты не использовать.
3. Сформулировать текст `recommendation`; при необходимости заполнить `recommendation_extra`.
4. Описать `conditions` только по слотам из раздела 5 и только операторами `eq/lt/lte/gt/gte`.
5. Добавить метод в `_CodeTravelExpertEngine` с парой декораторов: внешний `_register_rule`,
   внутренний `@Rule`. Для равенств хватает шаблона `TravelInput(...)`; для `lt/lte/gt/gte`
   нужен `MATCH.<slot>` и `TEST(lambda ...)`, повторяющий порог из `conditions`.
6. В теле метода вызвать `self.register_match("<name>")`.
7. Проверить результат: открыть `/test?run_tests=1` — новое правило появится в цепочке прямого
   вывода как `rule-matched` или `rule-rejected`; затем отправить форму на `/` и посмотреть
   `selected_rule` в новом файле `consultation/*.json`.
8. Прогнать релевантные тесты: `tests/test_rules.py` (выбор правил и fallback),
   `tests/test_prototype_testing.py` (сценарии `/test`), `tests/test_rules_yaml_parity.py`
   (сверка с YAML, если экспорт правил есть в `knowledge/rules/`).

Шаблоны обоих вариантов (только `eq` и с порогом) приведены в разделе 2.3.

## 7. Статус YAML

### 7.1 Что уже реализовано

- `app/rules_loader.py`: `load_rules(path_or_dir)` читает один файл или каталог (`*.yaml`
  по алфавиту) и возвращает `list[RuleMetadata]`; `validate_rules(metas)` проверяет готовые
  метаданные.
- `app/rules.py`: `build_engine_from_metadata(metas)` валидирует список, запрещает имя
  `default-recommendation` и приоритет `<= -1000`, генерирует правила через `_build_rule`
  (для `eq` — литерал в шаблоне, для остальных операторов — `MATCH` + `TEST`) и возвращает
  `TravelRuleEngine` с синтезированным классом `_GeneratedTravelExpertEngine`.
- пример формата: `knowledge/rules/_backend_smoke.yaml` на два правила;
- `tests/test_rules_yaml_parity.py`: сравнивает `matched_rules`, `selected_rule` и
  `recommendation` кодового и YAML-движков на семи профилях.

### 7.2 Схема YAML-файла

Файл — список правил; `recommendation` задаётся строкой либо объектом с обязательным `text`:

```yaml
- name: backend-smoke-warm
  priority: 350
  recommendation:
    text: "Smoke: тёплый отдых"
  conditions:
    - slot: climate
      op: eq
      value: warm

- name: backend-smoke-budget
  priority: 349
  recommendation: "Smoke: бюджетный отдых"
  conditions:
    - slot: budget_rub
      op: lt
      value: 50000
```

Объектная форма рекомендации с необязательными полями:

```yaml
- name: example-structured
  priority: 300
  recommendation:
    text: "Экскурсионный тур по Золотому кольцу"
    kind: excursion
    destination: "Золотое кольцо"
    price_from: 45000
    duration_days: 5
    source_url: "https://example.org/tour"
  conditions:
    - slot: travel_type
      op: eq
      value: culture
```

Загрузчик понимает только эти поля: неизвестное поле в `recommendation` отклоняется, `text`
обязателен, `kind` ограничен значениями `tour`, `package`, `excursion`, строковые и целые поля
проверяются по типу. Ошибки сообщаются как `ValueError` с указанием файла, номера правила и поля.

### 7.3 Чего ещё нет

Приложение по-прежнему берёт правила из кода: `init_rule_engine()` создаёт
`TravelRuleEngine()` с классом по умолчанию `_CodeTravelExpertEngine`. Переключателя
код/YAML в текущей реализации нет — ни переменной окружения, ни настройки `Flask`,
ни параметра командной строки. Экспортированного файла с 67 правилами в `knowledge/rules/`
нет, поэтому тест паритета пропускается (`skipTest`), а единственный YAML-файл — smoke-пример
на два правила. Каркас готов и покрыт проверками, но к рабочему приложению не подключён.

## 8. Качество базы знаний

### 8.1 Что проверяется автоматически

`validate_rules()` (и `load_rules()`, который вызывает ту же проверку) контролирует:

| Проверка | Реакция |
| --- | --- |
| `name` — непустая строка | `ValueError` |
| `priority` — целое число | `ValueError` |
| повтор имени | `ValueError` с указанием первого вхождения |
| повтор приоритета | `ValueError` с указанием первого вхождения |
| `recommendation` — непустая строка | `ValueError` |
| `recommendation_extra.text` совпадает с `recommendation` | `ValueError` |
| `kind` входит в `tour`/`package`/`excursion` | `ValueError` |
| `destination`, `source_url` — строки | `ValueError` |
| `price_from`, `duration_days` — целые | `ValueError` |
| слот условия есть в `TRAVEL_FACTS` | `ValueError: slot: неизвестный слот` |
| оператор из `eq`/`lt`/`lte`/`gt`/`gte` | `ValueError: op: неизвестный оператор` |
| тип значения: целое для упорядочивающих операторов по целочисленному слоту, иначе строка или целое | `ValueError` |

Важное ограничение: приложение не вызывает `validate_rules()` ни при старте, ни на кодовой базе;
перечисленные инварианты относятся к YAML-пути, а кодовая база проверяется только тестами поведения.

### 8.2 Что проверяется вручную

- дубли условий: правила с одинаковым набором `conditions` и разными текстами;
- конфликты: одинаковые условия и разные рекомендации, которые выбираются только приоритетом;
- затенение: правило, у которого более приоритетный конкурент срабатывает при любом наборе
  фактов, удовлетворяющем первому;
- недостижимость: значения условий, которых нет среди вариантов формы, и пороги вне
  допустимых диапазонов (`budget_rub >= 1000`, `trip_days` от 1 до 60);
- покрытие типов отдыха: у каждого из восьми значений `travel_type` есть общее правило
  (`business-general` 250, `eco-general` 249, `education-general` 248, `health-general` 247,
  `culture-general` 246, `relax-general` 245, `active-general` 244, `mixed-general` 243),
  а пустой набор фактов закрывает `default-recommendation`;
- качество текстов рекомендаций: отсутствие дублей формулировок и обещаний, которых система
  не может подтвердить.

Значения всех условий действующих правил присутствуют среди вариантов формы — в частности,
`hobby=dance` есть в `TRAVEL_FACTS`, поэтому правило `dance-culture-festival` достижимо.

### 8.3 Известные проблемы базы

- Дубликат приоритета 310: `active-short-budget` и `mixed-family-culture`. `validate_rules()`
  такой дубль запрещает, но для кодовой базы не запускается, поэтому проблема не проявляется
  как ошибка. Последствие — неопределённый победитель при одновременном срабатывании обоих
  правил (сравнение в `register_match()` строгое, побеждает сработавшее первым).
- `recommendation_extra` не заполнен ни у одного правила, поэтому структурированные поля
  рекомендации в консультациях не сохраняются.
- `notes` не входит в слоты и на вывод не влияет, хотя сохраняется в `input`.

### 8.4 Чего в проекте нет

- импортёров сторонних источников и генерации YAML-черновиков — в текущей реализации отсутствуют;
- статуса черновика `status: draft` и перевода `draft` → `approved` — отсутствуют;
- атрибуции источников в базе: поле `source_url` объявлено в `Recommendation` и проверяется
  загрузчиком, но ни одно правило его не заполняет, а отдельного хранилища источников нет;
- автоматического чекера качества: проверки из 8.2 выполняются ревью, отчёта о качестве
  база знаний не формирует;
- переключателя между правилами в коде и в YAML — отсутствует.

См. также [architecture.md](architecture.md) — поток вывода, explain и хранение консультаций.
