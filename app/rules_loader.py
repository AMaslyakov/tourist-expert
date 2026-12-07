from __future__ import annotations

from collections.abc import Iterable
from dataclasses import fields
from pathlib import Path
from typing import get_args

import yaml

from app.knowledge import ConditionSpec, Operator, TRAVEL_FACTS
from app.rules import Recommendation, RecommendationKind, RuleMetadata


_FACT_TYPES = {
    spec.fact_slot: spec.field_type for spec in TRAVEL_FACTS if spec.fact_slot is not None
}
_OPERATORS = frozenset(get_args(Operator))
_RECOMMENDATION_KINDS = frozenset(get_args(RecommendationKind))
_RECOMMENDATION_FIELDS = frozenset(field.name for field in fields(Recommendation))


def load_rules(path_or_dir: str | Path) -> list[RuleMetadata]:
    """Загрузить и проверить правила из файла или каталога YAML-файлов."""
    path = Path(path_or_dir)
    files = [path]
    if path.is_dir():
        files = sorted(
            file
            for pattern in ("*.yml", "*.yaml")
            for file in path.glob(pattern)
            if file.is_file()
        )
        if not files:
            raise ValueError(f"{path}: в каталоге нет файлов *.yml или *.yaml")

    entries = [entry for file in files for entry in _read_rules(file)]
    _validate_entries(entries)
    return [meta for _, meta in entries]


def validate_rules(metas: Iterable[RuleMetadata]) -> None:
    """Проверить метаданные правил, в том числе дубли имён и приоритетов."""
    _validate_entries(
        (f"правило #{index} ({meta.name!r})", meta)
        for index, meta in enumerate(metas, start=1)
    )


def _read_rules(path: Path) -> Iterable[tuple[str, RuleMetadata]]:
    try:
        with path.open(encoding="utf-8") as source:
            rules = yaml.safe_load(source)
    except (OSError, UnicodeError, yaml.YAMLError) as exc:
        raise ValueError(f"{path}: не удалось прочитать YAML: {exc}") from exc

    if not isinstance(rules, list):
        raise ValueError(f"{path}: ожидается список правил")

    for index, rule in enumerate(rules, start=1):
        location = f"{path}, правило #{index}"
        if not isinstance(rule, dict):
            raise ValueError(f"{location}: ожидается объект правила")

        name = rule.get("name")
        if isinstance(name, str) and name:
            location = f"{location} ({name!r})"

        recommendation = _read_recommendation(rule.get("recommendation"), location)
        conditions = rule.get("conditions")
        if not isinstance(conditions, list):
            raise ValueError(f"{location}, conditions: ожидается список условий")

        yield location, RuleMetadata(
            name=name,
            priority=rule.get("priority"),
            recommendation=recommendation.text,
            conditions=tuple(
                _read_condition(condition, f"{location}, conditions[{i}]")
                for i, condition in enumerate(conditions)
            ),
            recommendation_extra=recommendation,
        )


def _read_recommendation(value: object, location: str) -> Recommendation:
    if isinstance(value, str):
        return Recommendation(text=value)
    if not isinstance(value, dict):
        raise ValueError(f"{location}, recommendation: ожидается строка или объект")
    unknown_fields = value.keys() - _RECOMMENDATION_FIELDS
    if unknown_fields:
        field = min(unknown_fields, key=repr)
        raise ValueError(f"{location}, recommendation.{field}: неизвестное поле")
    if "text" not in value:
        raise ValueError(f"{location}, recommendation.text: обязательное поле")
    try:
        return Recommendation(**value)
    except ValueError as exc:
        raise ValueError(f"{location}, {exc}") from exc


def _read_condition(value: object, location: str) -> ConditionSpec:
    if not isinstance(value, dict):
        raise ValueError(f"{location}: ожидается объект условия")
    return ConditionSpec(slot=value.get("slot"), op=value.get("op"), value=value.get("value"))


def _validate_entries(entries: Iterable[tuple[str, RuleMetadata]]) -> None:
    names: dict[str, str] = {}
    priorities: dict[int, str] = {}
    for location, meta in entries:
        if not isinstance(meta.name, str) or not meta.name.strip():
            raise ValueError(f"{location}, name: ожидается непустая строка")
        if type(meta.priority) is not int:
            raise ValueError(f"{location}, priority: ожидается целое число")
        if meta.name in names:
            raise ValueError(f"{location}, name: дублирует {names[meta.name]}")
        if meta.priority in priorities:
            raise ValueError(
                f"{location}, priority: значение {meta.priority} уже задано в "
                f"{priorities[meta.priority]}"
            )

        _validate_recommendation(meta, location)
        for index, condition in enumerate(meta.conditions):
            _validate_condition(condition, f"{location}, conditions[{index}]")

        names[meta.name] = location
        priorities[meta.priority] = location


def _validate_recommendation(meta: RuleMetadata, location: str) -> None:
    if not isinstance(meta.recommendation, str) or not meta.recommendation.strip():
        raise ValueError(f"{location}, recommendation.text: ожидается непустая строка")

    recommendation = meta.recommendation_extra
    if recommendation is None:
        return
    if recommendation.text != meta.recommendation:
        raise ValueError(f"{location}, recommendation.text: не совпадает с текстом правила")

    kind = recommendation.kind
    if kind is not None and (not isinstance(kind, str) or kind not in _RECOMMENDATION_KINDS):
        raise ValueError(f"{location}, recommendation.kind: ожидается tour, package или excursion")
    for field in ("destination", "source_url"):
        value = getattr(recommendation, field)
        if value is not None and not isinstance(value, str):
            raise ValueError(f"{location}, recommendation.{field}: ожидается строка")
    for field in ("price_from", "duration_days"):
        value = getattr(recommendation, field)
        if value is not None and type(value) is not int:
            raise ValueError(f"{location}, recommendation.{field}: ожидается целое число")


def _validate_condition(condition: ConditionSpec, location: str) -> None:
    slot, op, value = condition.slot, condition.op, condition.value
    if not isinstance(slot, str) or slot not in _FACT_TYPES:
        raise ValueError(f"{location}, slot: неизвестный слот {slot!r}")
    if not isinstance(op, str) or op not in _OPERATORS:
        raise ValueError(f"{location}, op: неизвестный оператор {op!r}")
    if op != "eq" and _FACT_TYPES[slot] == "integer":
        if type(value) is not int:
            raise ValueError(f"{location}, value: для {slot!r} и {op!r} ожидается целое число")
    elif not isinstance(value, str) and type(value) is not int:
        raise ValueError(f"{location}, value: ожидается строка или целое число")
