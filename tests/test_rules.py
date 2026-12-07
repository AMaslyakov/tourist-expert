from __future__ import annotations

import unittest
from pathlib import Path
from unittest.mock import mock_open, patch

from app.rules import (
    BackwardResult,
    EvaluationResult,
    RuleMetadata,
    TravelRuleEngine,
    build_production_rule_engine,
)
from app.rules_loader import load_rules


class RecommendationImageCategoryTests(unittest.TestCase):
    def _load_rule(self, recommendation: str) -> RuleMetadata:
        source = (
            "- name: example\n"
            "  priority: 10\n"
            "  conditions: []\n"
            f"  recommendation: {recommendation}\n"
        )
        with patch.object(Path, "open", mock_open(read_data=source)):
            return load_rules("rules.yaml")[0]

    def test_yaml_accepts_supported_categories(self) -> None:
        for category in ("sea", "mountain", "city", "nature"):
            with self.subTest(category=category):
                rule = self._load_rule(f"{{text: Маршрут, image_category: {category}}}")
                self.assertEqual(rule.recommendation_extra.image_category, category)

    def test_yaml_accepts_legacy_recommendations(self) -> None:
        for value in ("Маршрут", "{text: Маршрут, kind: tour}"):
            with self.subTest(value=value):
                rule = self._load_rule(value)
                self.assertEqual(rule.recommendation, "Маршрут")
                self.assertIsNone(rule.recommendation_extra.image_category)

    def test_yaml_rejects_invalid_image_category(self) -> None:
        for value in ("forest", "[sea]"):
            with self.subTest(value=value), self.assertRaisesRegex(
                ValueError, r"rules\.yaml, правило #1 \('example'\), recommendation\.image_category:"
            ):
                self._load_rule(f"{{text: Маршрут, image_category: {value}}}")


class RuleEngineTests(unittest.TestCase):
    def setUp(self) -> None:
        self.engine = build_production_rule_engine()

    def test_rules_count_is_not_empty(self) -> None:
        self.assertGreaterEqual(self.engine.rules_count(), 50)

    def test_selected_rule_image_categories(self) -> None:
        cases = (
            ({"climate": "warm", "season": "summer"}, "warm-summer-beach", "sea"),
            (
                {"season": "winter", "climate": "cold", "travel_type": "active"},
                "winter-active-ski",
                "mountain",
            ),
            ({"travel_type": "business"}, "business-general", "city"),
            (
                {"travel_type": "eco", "season": "spring", "hobby": "hiking"},
                "eco-spring-hike",
                "nature",
            ),
            (
                {"travel_type": "relax", "trip_days": 8, "budget_rub": 90000},
                "relax-medium-resort",
                "sea",
            ),
            ({"travel_type": "mixed", "trip_days": 8}, "mixed-week-combo", None),
            ({}, "default-recommendation", None),
        )
        for facts, rule_name, expected_category in cases:
            with self.subTest(rule=rule_name):
                result = self.engine.evaluate(facts, explain=True)
                self.assertEqual(result.selected_rule, rule_name)
                metadata = self.engine.engine.rule_metadata[result.selected_rule]
                details = metadata.recommendation_extra
                self.assertEqual(details.image_category if details else None, expected_category)
                if details:
                    self.assertEqual(details.text, result.recommendation)

    def test_premium_relax_path(self) -> None:
        recommendation = self.engine.evaluate(
            {
                "climate": "warm",
                "travel_type": "relax",
                "companions": "couple",
                "budget_rub": 150000,
                "trip_days": 10,
                "hobby": "museum",
            }
        )
        self.assertIn("пляжный отдых", recommendation.lower())

    def test_default_fallback_path(self) -> None:
        recommendation = self.engine.evaluate(
            {
                "climate": "cold",
                "budget_rub": 90000,
                "season": "winter",
            }
        )
        self.assertIn("универсальный экскурсионный отдых", recommendation)

    def test_explain_mode_returns_selected_rule(self) -> None:
        result = self.engine.evaluate(
            {
                "climate": "warm",
                "travel_type": "relax",
                "companions": "couple",
                "budget_rub": 130000,
                "trip_days": 9,
                "hobby": "museum",
            },
            explain=True,
        )

        self.assertIsInstance(result, EvaluationResult)
        self.assertEqual(result.selected_rule, "warm-relax-premium")
        self.assertIn("warm-relax-premium", result.matched_rules)
        self.assertGreater(len(result.steps), 50)

    def test_backward_goal_success(self) -> None:
        result = self.engine.backward(
            goal="*",
            known_facts={
                "season": "summer",
                "climate": "warm",
                "travel_type": "relax",
                "budget_rub": 140000,
                "service_level": "premium",
                "visa_mode": "visa_ready",
                "insurance": "yes",
            },
            explain=True,
        )

        self.assertIsInstance(result, BackwardResult)
        self.assertTrue(result.achieved)
        self.assertEqual(result.selected_rule, "warm-relax-premium")
        self.assertIn("warm-relax-premium", result.matched_rules)
        self.assertIsNotNone(result.proof)
        self.assertEqual(result.proof["type"], "goal")
        self.assertEqual(result.proof["goal"], "*")
        step_names = [step["step"] for step in result.steps]
        self.assertIn("prove-goal", step_names)
        self.assertIn("try-rule", step_names)
        self.assertIn("prove-condition", step_names)
        self.assertGreater(len(result.steps), 50)

    def test_backward_goal_not_found(self) -> None:
        result = self.engine.backward(
            goal="unknown-goal",
            known_facts={
                "climate": "warm",
                "travel_type": "relax",
                "budget_rub": 140000,
            },
            explain=True,
        )

        self.assertIsInstance(result, BackwardResult)
        self.assertFalse(result.achieved)
        self.assertIsNone(result.selected_rule)
        self.assertEqual(result.steps[-1]["step"], "goal-not-found")


if __name__ == "__main__":
    unittest.main()
