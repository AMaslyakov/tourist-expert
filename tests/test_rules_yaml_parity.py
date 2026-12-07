from __future__ import annotations

import unittest
from collections.abc import Mapping
from pathlib import Path
from typing import Any, cast

from app.knowledge import ConditionSpec, DEFAULT_RECOMMENDATION
from app.rules import (
    BackwardResult,
    DEFAULT_RULE_NAME,
    EvaluationResult,
    Recommendation,
    RuleMetadata,
    TravelRuleEngine,
    _CodeTravelExpertEngine,
    build_engine_from_metadata,
    build_production_rule_engine,
)
from app.rules_loader import load_rules


PROFILES = (
    {},
    {"climate": "warm", "travel_type": "relax", "budget_rub": 100000},
    {"climate": "warm", "travel_type": "relax", "budget_rub": 99999},
    {
        "season": "summer",
        "climate": "warm",
        "companions": "family",
        "travel_type": "relax",
        "budget_rub": 150000,
        "trip_days": 10,
    },
    {
        "season": "winter",
        "climate": "cold",
        "companions": "friends",
        "travel_type": "active",
        "hobby": "hiking",
        "budget_rub": 80000,
        "trip_days": 5,
    },
    {"travel_type": "culture", "hobby": "dance", "budget_rub": 45000, "trip_days": 3},
    {"travel_type": "education", "hobby": "food", "budget_rub": 70000, "trip_days": 7},
)


class RulesYamlParityTests(unittest.TestCase):
    def _load_engines(self) -> tuple[TravelRuleEngine, TravelRuleEngine, list[RuleMetadata]]:
        rules_path = (
            Path(__file__).resolve().parents[1]
            / "knowledge"
            / "rules"
            / "general.yml"
        )
        exported_metadata = load_rules(rules_path)
        exported_by_name = {rule.name: rule for rule in exported_metadata}
        self.assertEqual(len(exported_metadata), 68)
        self.assertEqual(
            sum(rule.name == DEFAULT_RULE_NAME for rule in exported_metadata),
            1,
        )

        fallback = exported_by_name[DEFAULT_RULE_NAME]
        self.assertEqual(fallback.priority, -1000)
        self.assertEqual(fallback.recommendation, DEFAULT_RECOMMENDATION)
        self.assertEqual(fallback.conditions, ())

        metadata = [
            rule for rule in exported_metadata if rule.name != DEFAULT_RULE_NAME
        ]
        self.assertEqual(len(metadata), 67)
        code_engine = TravelRuleEngine(engine_class=_CodeTravelExpertEngine)
        yaml_engine = build_engine_from_metadata(metadata)
        code_metadata = code_engine.engine.rule_metadata
        expected_names = set(code_metadata) - {DEFAULT_RULE_NAME}
        self.assertSetEqual({rule.name for rule in metadata}, expected_names)

        yaml_by_name = {rule.name: rule for rule in metadata}
        for name in sorted(expected_names):
            self.assertEqual(yaml_by_name[name].priority, code_metadata[name].priority)
            self.assertEqual(
                yaml_by_name[name].recommendation,
                code_metadata[name].recommendation,
            )
            self.assertEqual(yaml_by_name[name].conditions, code_metadata[name].conditions)

        self.assertEqual(
            yaml_engine.engine.rule_metadata[DEFAULT_RULE_NAME],
            code_metadata[DEFAULT_RULE_NAME],
        )
        return code_engine, build_production_rule_engine(), metadata

    @staticmethod
    def _satisfying_profile(rule: RuleMetadata) -> dict[str, object]:
        profile: dict[str, object] = {}
        numeric_conditions: dict[str, list[ConditionSpec]] = {}
        for condition in rule.conditions:
            if condition.op == "eq":
                profile[condition.slot] = condition.value
            else:
                numeric_conditions.setdefault(condition.slot, []).append(condition)

        for slot, conditions in numeric_conditions.items():
            lower: int | None = None
            upper: int | None = None
            for condition in conditions:
                if type(condition.value) is not int:
                    raise AssertionError(
                        f"Ordered condition in {rule.name!r} must use an integer"
                    )
                value = condition.value
                if condition.op == "gt":
                    candidate = value + 1
                    lower = candidate if lower is None else max(lower, candidate)
                elif condition.op == "gte":
                    lower = value if lower is None else max(lower, value)
                elif condition.op == "lt":
                    candidate = value - 1
                    upper = candidate if upper is None else min(upper, candidate)
                elif condition.op == "lte":
                    upper = value if upper is None else min(upper, value)

            selected = lower if lower is not None else 0
            if upper is not None and selected > upper:
                raise AssertionError(f"Rule {rule.name!r} has contradictory {slot} bounds")
            profile[slot] = selected
        return profile

    def _assert_result_parity(
        self,
        code_engine: TravelRuleEngine,
        yaml_engine: TravelRuleEngine,
        profile: Mapping[str, Any],
    ) -> None:
        expected = code_engine.evaluate(profile, explain=True)
        actual = yaml_engine.evaluate(profile, explain=True)
        self.assertIsInstance(expected, EvaluationResult)
        self.assertIsInstance(actual, EvaluationResult)
        expected = cast(EvaluationResult, expected)
        actual = cast(EvaluationResult, actual)
        self.assertEqual(actual.matched_rules, expected.matched_rules, "matched_rules")
        self.assertEqual(actual.selected_rule, expected.selected_rule, "selected_rule")
        self.assertEqual(actual.recommendation, expected.recommendation, "recommendation")
        expected_extra = code_engine.engine.rule_metadata[
            expected.selected_rule
        ].recommendation_extra
        actual_extra = yaml_engine.engine.rule_metadata[
            actual.selected_rule
        ].recommendation_extra
        self.assertEqual(
            self._recommendation_fields(expected_extra),
            self._recommendation_fields(actual_extra),
            "selected recommendation metadata",
        )
        self.assertEqual(actual.passes, expected.passes, "passes")
        self.assertEqual(actual.steps, expected.steps, "forward explain steps")

        expected_backward = code_engine.backward(
            goal="*", known_facts=profile, explain=True
        )
        actual_backward = yaml_engine.backward(
            goal="*", known_facts=profile, explain=True
        )
        self.assertIsInstance(expected_backward, BackwardResult)
        self.assertIsInstance(actual_backward, BackwardResult)
        expected_backward = cast(BackwardResult, expected_backward)
        actual_backward = cast(BackwardResult, actual_backward)
        self.assertEqual(actual_backward.achieved, expected_backward.achieved)
        self.assertEqual(actual_backward.selected_rule, expected_backward.selected_rule)
        self.assertEqual(actual_backward.matched_rules, expected_backward.matched_rules)
        self.assertEqual(actual_backward.recommendation, expected_backward.recommendation)
        self.assertEqual(actual_backward.passes, expected_backward.passes)
        self.assertEqual(actual_backward.steps, expected_backward.steps)
        self.assertEqual(actual_backward.proof, expected_backward.proof)

        selected_rule = expected.selected_rule
        expected_goal = code_engine.backward(
            goal=selected_rule, known_facts=profile, explain=True
        )
        actual_goal = yaml_engine.backward(
            goal=selected_rule, known_facts=profile, explain=True
        )
        self.assertIsInstance(expected_goal, BackwardResult)
        self.assertIsInstance(actual_goal, BackwardResult)
        expected_goal = cast(BackwardResult, expected_goal)
        actual_goal = cast(BackwardResult, actual_goal)
        self.assertEqual(actual_goal.achieved, expected_goal.achieved)
        self.assertEqual(actual_goal.selected_rule, expected_goal.selected_rule)
        self.assertEqual(actual_goal.matched_rules, expected_goal.matched_rules)
        self.assertEqual(actual_goal.recommendation, expected_goal.recommendation)
        self.assertEqual(actual_goal.steps, expected_goal.steps)
        self.assertEqual(actual_goal.proof, expected_goal.proof)

    @staticmethod
    def _recommendation_fields(
        recommendation: Recommendation | None,
    ) -> tuple[object, ...]:
        if recommendation is None:
            return (None, None, None, None, None, None)
        return (
            recommendation.kind,
            recommendation.destination,
            recommendation.price_from,
            recommendation.duration_days,
            recommendation.source_url,
            recommendation.image_category,
        )

    def test_exported_rules_match_code_engine(self) -> None:
        code_engine, yaml_engine, metadata = self._load_engines()

        for profile in PROFILES:
            with self.subTest(profile=profile):
                self._assert_result_parity(code_engine, yaml_engine, profile)

        for rule in metadata:
            profile = self._satisfying_profile(rule)
            with self.subTest(rule_scenario=rule.name, profile=profile):
                self._assert_result_parity(code_engine, yaml_engine, profile)
                expected = code_engine.evaluate(profile, explain=True)
                expected = cast(EvaluationResult, expected)
                self.assertIn(rule.name, expected.matched_rules)

    def test_ordered_condition_boundaries_match_code_engine(self) -> None:
        code_engine, yaml_engine, metadata = self._load_engines()
        for rule in metadata:
            base_profile = self._satisfying_profile(rule)
            for condition in rule.conditions:
                if condition.op == "eq":
                    continue
                if type(condition.value) is not int:
                    self.fail(f"Ordered condition in {rule.name!r} must use an integer")
                for value in (condition.value - 1, condition.value, condition.value + 1):
                    profile = dict(base_profile)
                    profile[condition.slot] = value
                    with self.subTest(
                        rule=rule.name,
                        slot=condition.slot,
                        operator=condition.op,
                        boundary=value,
                    ):
                        self._assert_result_parity(code_engine, yaml_engine, profile)


if __name__ == "__main__":
    unittest.main()
