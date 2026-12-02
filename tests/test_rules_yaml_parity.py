from __future__ import annotations

import unittest
from pathlib import Path

from app.rules import (
    DEFAULT_RULE_NAME,
    EvaluationResult,
    TravelRuleEngine,
    build_engine_from_metadata,
)
from app.rules_loader import load_rules


PROFILES = (
    {},
    {"climate": "warm", "travel_type": "relax", "budget_rub": "100000"},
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
    def test_exported_rules_match_code_engine(self) -> None:
        rules_dir = Path(__file__).resolve().parents[1] / "knowledge" / "rules"
        exported_files = sorted(
            path for path in rules_dir.glob("*.yaml")
            if path.name != "_backend_smoke.yaml" and path.is_file()
        )
        if not exported_files:
            self.skipTest("Ожидается экспорт правил в knowledge/rules/.")

        metadata = [rule for path in exported_files for rule in load_rules(path)]
        code_engine = TravelRuleEngine()
        yaml_engine = build_engine_from_metadata(metadata)
        expected_names = set(code_engine.engine.rule_metadata) - {DEFAULT_RULE_NAME}
        self.assertSetEqual({rule.name for rule in metadata}, expected_names)

        for profile in PROFILES:
            with self.subTest(profile=profile):
                expected = code_engine.evaluate(profile, explain=True)
                actual = yaml_engine.evaluate(profile, explain=True)
                self.assertIsInstance(expected, EvaluationResult)
                self.assertIsInstance(actual, EvaluationResult)
                self.assertEqual(actual.matched_rules, expected.matched_rules, "matched_rules")
                self.assertEqual(actual.selected_rule, expected.selected_rule, "selected_rule")
                self.assertEqual(actual.recommendation, expected.recommendation, "recommendation")


if __name__ == "__main__":
    unittest.main()
