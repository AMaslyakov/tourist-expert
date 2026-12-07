#!/usr/bin/env python3
# Скрипт экспортирует метаданные правил из app/rules.py в
# knowledge/rules/general.yml и проверяет сформированный файл.
# Для запуска требуется активировать виртуальное окружение проекта
# с установленными зависимостями.
#
# Linux/macOS, из корня проекта:
#   source venv/bin/activate
#   python tools/convert_rules.py
#
# Windows PowerShell, из корня проекта:
#   .\venv\Scripts\Activate.ps1
#   py tools\convert_rules.py
#
# Скрипт предназначен для одноразового экспорта и не запускает
# механизм рекомендаций приложения.

from __future__ import annotations

import sys
from pathlib import Path
from typing import Any

EXPECTED_RULE_COUNT = 67
DEFAULT_RULE_NAME = "default-recommendation"
EXPECTED_OPERATORS = {"eq", "lt", "lte", "gt", "gte"}


def fail(message: str) -> None:
    raise RuntimeError(message)


def _project_root() -> Path:
    # tools/convert_rules.py -> project root
    return Path(__file__).resolve().parents[1]


def _condition_to_dict(condition: Any, rule_name: str, index: int) -> dict[str, Any]:
    slot = getattr(condition, "slot", None)
    op = getattr(condition, "op", None)
    value = getattr(condition, "value", None)

    if not isinstance(slot, str) or not slot:
        fail(f"Правило '{rule_name}', условие #{index}: некорректный slot: {slot!r}")
    if op not in EXPECTED_OPERATORS:
        fail(f"Правило '{rule_name}', условие #{index}: неподдерживаемый оператор: {op!r}")
    # bool is a subclass of int, but is not an allowed condition value here.
    if isinstance(value, bool) or not isinstance(value, (str, int)):
        fail(
            f"Правило '{rule_name}', условие #{index}: неподдерживаемый тип value: "
            f"{type(value).__name__} ({value!r})"
        )

    return {"slot": slot, "op": op, "value": value}


def _rule_to_dict(metadata: Any, fact_slots: set[str]) -> dict[str, Any]:
    name = getattr(metadata, "name", None)
    priority = getattr(metadata, "priority", None)
    recommendation = getattr(metadata, "recommendation", None)
    recommendation_extra = getattr(metadata, "recommendation_extra", None)
    conditions = getattr(metadata, "conditions", None)

    if not isinstance(name, str) or not name:
        fail(f"Обнаружено правило с некорректным именем: {name!r}")
    if isinstance(priority, bool) or not isinstance(priority, int):
        fail(f"Правило '{name}': priority должен быть целым числом, получено {priority!r}")
    if not isinstance(recommendation, str):
        fail(f"Правило '{name}': recommendation должна быть строкой")
    if not isinstance(conditions, (tuple, list)):
        fail(f"Правило '{name}': conditions должны быть последовательностью")

    serialized_conditions = []
    for index, condition in enumerate(conditions, start=1):
        item = _condition_to_dict(condition, name, index)
        if item["slot"] not in fact_slots:
            fail(
                f"Правило '{name}', условие #{index}: слот '{item['slot']}' "
                "не найден среди TRAVEL_FACTS (fact_slot или name)"
            )
        serialized_conditions.append(item)

    serialized_recommendation: str | dict[str, Any] = recommendation
    if recommendation_extra is not None:
        extra_fields = (
            "kind",
            "destination",
            "price_from",
            "duration_days",
            "source_url",
            "image_category",
        )
        extra = {
            field: getattr(recommendation_extra, field)
            for field in extra_fields
            if getattr(recommendation_extra, field, None) is not None
        }
        extra_text = getattr(recommendation_extra, "text", None)
        if extra_text != recommendation:
            fail(
                f"Правило '{name}': recommendation_extra.text не совпадает "
                "с recommendation"
            )
        if extra:
            serialized_recommendation = {"text": recommendation, **extra}

    return {
        "name": name,
        "priority": priority,
        "recommendation": serialized_recommendation,
        "conditions": serialized_conditions,
    }


def _collect_source_metadata(rules_module: Any) -> list[Any]:
    # The base engine only defines the fallback rule. Application rules are
    # declared on _CodeTravelExpertEngine.
    engine_class = rules_module._CodeTravelExpertEngine

    # Detect duplicate names before _collect_rule_metadata() puts entries in a
    # dict, where a duplicate key would otherwise silently overwrite a rule.
    decorated_metadata = []
    names: set[str] = set()
    for attr_name in dir(engine_class):
        attr = getattr(engine_class, attr_name)
        metadata = getattr(attr, "_travel_rule_metadata", None)
        if metadata is None:
            continue
        name = getattr(metadata, "name", None)
        if not isinstance(name, str) or not name:
            fail(f"Метаданные метода '{attr_name}' содержат некорректное имя правила: {name!r}")
        if name == DEFAULT_RULE_NAME:
            fail(
                f"Обычное правило '{attr_name}' использует зарезервированное имя "
                f"'{DEFAULT_RULE_NAME}'"
            )
        if name in names:
            fail(f"Обнаружено повторяющееся имя правила: '{name}'")
        names.add(name)
        decorated_metadata.append(metadata)

    if len(decorated_metadata) != EXPECTED_RULE_COUNT:
        fail(
            "Неверное количество обычных правил: "
            f"ожидалось {EXPECTED_RULE_COUNT}, найдено {len(decorated_metadata)}"
        )

    collected = rules_module._collect_rule_metadata(engine_class)
    if not isinstance(collected, dict) or not collected:
        fail("_collect_rule_metadata() не вернул непустой словарь метаданных")

    if len(collected) != EXPECTED_RULE_COUNT + 1:
        fail(
            "Неверное общее количество метаданных: "
            f"ожидалось {EXPECTED_RULE_COUNT + 1}, найдено {len(collected)}"
        )

    if set(collected) != names | {DEFAULT_RULE_NAME}:
        missing = sorted((names | {DEFAULT_RULE_NAME}) - set(collected))
        extra = sorted(set(collected) - (names | {DEFAULT_RULE_NAME}))
        fail(f"Состав метаданных не совпадает с методами класса; отсутствуют: {missing}, лишние: {extra}")

    for key, metadata in collected.items():
        if key != getattr(metadata, "name", None):
            fail(
                f"Ключ метаданных '{key}' не совпадает с именем правила "
                f"'{getattr(metadata, 'name', None)}'"
            )

    return list(collected.values())


def _validate_default_rule(rule: dict[str, Any], default_recommendation: str) -> None:
    expected = {
        "name": DEFAULT_RULE_NAME,
        "priority": -1000,
        "recommendation": default_recommendation,
        "conditions": [],
    }
    if rule != expected:
        fail(f"Специальное правило '{DEFAULT_RULE_NAME}' имеет неверные метаданные: {rule!r}")


def _verify_export(
    target_path: Path,
    expected_rules: list[dict[str, Any]],
    default_recommendation: str,
) -> int:
    import yaml

    try:
        with target_path.open("r", encoding="utf-8") as stream:
            actual_rules = yaml.safe_load(stream)
    except (OSError, yaml.YAMLError) as exc:
        fail(f"Не удалось повторно прочитать YAML-файл '{target_path}': {exc}")

    if not isinstance(actual_rules, list):
        fail("Результат YAML должен быть списком правил")
    if len(actual_rules) != len(expected_rules):
        fail(
            f"Количество YAML-записей не совпадает: ожидалось {len(expected_rules)}, "
            f"получено {len(actual_rules)}"
        )

    expected_by_name = {item["name"]: item for item in expected_rules}
    actual_names: list[str] = []
    checked_conditions = 0

    for index, actual in enumerate(actual_rules, start=1):
        if not isinstance(actual, dict):
            fail(f"YAML-запись #{index} должна быть словарём")
        if set(actual) != {"name", "priority", "recommendation", "conditions"}:
            fail(
                f"YAML-запись #{index}: неверный набор полей: "
                f"{sorted(actual) if all(isinstance(k, str) for k in actual) else actual.keys()}"
            )

        name = actual.get("name")
        if not isinstance(name, str) or name not in expected_by_name:
            fail(f"YAML-запись #{index}: неизвестное имя правила {name!r}")
        if name in actual_names:
            fail(f"YAML содержит повторную запись правила '{name}'")
        actual_names.append(name)

        expected = expected_by_name[name]
        for field in ("priority", "recommendation", "conditions"):
            if actual[field] != expected[field]:
                fail(
                    f"Правило '{name}', поле '{field}': ожидалось "
                    f"{expected[field]!r}, получено {actual[field]!r}"
                )

        if isinstance(actual["priority"], bool) or not isinstance(actual["priority"], int):
            fail(f"Правило '{name}': priority после чтения YAML имеет неверный тип")
        actual_recommendation = actual["recommendation"]
        if isinstance(actual_recommendation, str):
            pass
        elif (
            isinstance(actual_recommendation, dict)
            and isinstance(actual_recommendation.get("text"), str)
        ):
            pass
        else:
            fail(
                f"Правило '{name}': recommendation после чтения YAML "
                "должна быть строкой или объектом с текстовым полем text"
            )
        if not isinstance(actual["conditions"], list):
            fail(f"Правило '{name}': conditions после чтения YAML не является списком")

        for condition_index, condition in enumerate(actual["conditions"], start=1):
            if not isinstance(condition, dict) or set(condition) != {"slot", "op", "value"}:
                fail(f"Правило '{name}', условие #{condition_index}: неверная структура")
            value = condition["value"]
            expected_value = expected["conditions"][condition_index - 1]["value"]
            if type(value) is not type(expected_value):
                fail(
                    f"Правило '{name}', условие #{condition_index}, поле 'value': "
                    f"ожидался тип {type(expected_value).__name__}, "
                    f"получен {type(value).__name__}"
                )
            checked_conditions += 1

    if set(actual_names) != set(expected_by_name):
        missing = sorted(set(expected_by_name) - set(actual_names))
        fail(f"В YAML отсутствуют правила: {missing}")

    default_rule = next(item for item in actual_rules if item["name"] == DEFAULT_RULE_NAME)
    _validate_default_rule(default_rule, default_recommendation)
    return checked_conditions


def main() -> int:
    project_root = _project_root()
    if str(project_root) not in sys.path:
        sys.path.insert(0, str(project_root))

    try:
        import yaml
    except ImportError as exc:
        fail(
            "Не найдена PyYAML. Установите её только в виртуальное окружение проекта: "
            "python -m pip install PyYAML"
        )

    try:
        from app import rules as rules_module
        from app.knowledge import DEFAULT_RECOMMENDATION, TRAVEL_FACTS
    except Exception as exc:
        fail(f"Не удалось импортировать app.rules / app.knowledge: {exc}")

    fact_slots = {
        spec.fact_slot if spec.fact_slot is not None else spec.name
        for spec in TRAVEL_FACTS
    }

    metadata_items = _collect_source_metadata(rules_module)
    expected_rules = [_rule_to_dict(item, fact_slots) for item in metadata_items]

    default_metadata = next(
        (item for item in metadata_items if item.name == DEFAULT_RULE_NAME),
        None,
    )
    if default_metadata is None:
        fail(f"В метаданных отсутствует специальное правило '{DEFAULT_RULE_NAME}'")
    if (
        default_metadata.priority != -1000
        or default_metadata.recommendation != DEFAULT_RECOMMENDATION
        or tuple(default_metadata.conditions) != ()
    ):
        fail(f"Специальное правило '{DEFAULT_RULE_NAME}' не соответствует DEFAULT_RECOMMENDATION")

    target_path = project_root / "knowledge" / "rules" / "general.yml"
    try:
        target_path.parent.mkdir(parents=True, exist_ok=True)
        with target_path.open("w", encoding="utf-8", newline="\n") as stream:
            for rule in expected_rules:
                fragment = yaml.safe_dump(
                    [rule],
                    allow_unicode=True,
                    sort_keys=False,
                    default_flow_style=False,
                )
                stream.write(fragment)
                stream.flush()
    except (OSError, yaml.YAMLError) as exc:
        fail(f"Не удалось записать YAML-файл '{target_path}': {exc}")

    checked_conditions = _verify_export(
        target_path,
        expected_rules,
        DEFAULT_RECOMMENDATION,
    )
    print(
        f"Успешно перенесено правил: {len(expected_rules)} "
        f"(обычных: {EXPECTED_RULE_COUNT}, включая default-recommendation). "
        f"Проверено условий: {checked_conditions}. Файл: {target_path}"
    )
    return 0


if __name__ == "__main__":
    try:
        raise SystemExit(main())
    except Exception as exc:
        print(f"Ошибка переноса правил: {exc}", file=sys.stderr)
        raise SystemExit(1)
