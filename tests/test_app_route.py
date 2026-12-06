from __future__ import annotations

import json
import re
import unittest
from html.parser import HTMLParser
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch

from flask import render_template
from werkzeug.test import TestResponse

from app import _recommendation_image_context, create_app
from app.rules import Recommendation, RuleMetadata, build_engine_from_metadata


class RecommendationCoverParser(HTMLParser):
    def __init__(self, html: str) -> None:
        super().__init__()
        self.covers = []
        self.feed(html)
        self.close()

    def handle_starttag(self, tag, attrs) -> None:
        if tag == "img":
            image = dict(attrs)
            if "recommendation-media" in image.get("class", "").split():
                self.covers.append((image.get("src"), image.get("alt")))


class AppRouteTests(unittest.TestCase):
    def setUp(self) -> None:
        self.app = create_app()
        self.app.config["TESTING"] = True
        self.app.config["WTF_CSRF_ENABLED"] = False
        self.client = self.app.test_client()

    def finish_with_facts(self, facts: dict) -> TestResponse:
        # Recommendation tests start at the summary with an already completed draft.
        with self.client.session_transaction() as state:
            state["wizard_position"] = "summary"
            state["draft"] = facts
        return self.client.post("/", data={"action": "final"}, follow_redirects=True)

    def submit_wizard(self, **data: str) -> str:
        response = self.client.post("/", data=data, follow_redirects=True)
        self.assertEqual([r.status_code for r in response.history], [303])
        self.assertEqual(response.request.method, "GET")
        self.assertEqual(response.request.path, "/")
        self.assertEqual(response.request.query_string, b"")
        self.assertEqual(response.status_code, 200)
        return response.get_data(as_text=True)

    def test_reload_and_step_url_reset_an_active_wizard(self) -> None:
        for url in ("/", "/?step=4"):
            with self.subTest(url=url):
                self.submit_wizard(action="start")
                html = self.submit_wizard(
                    action="next", step="1", season="winter", climate="cold", visa_mode="any"
                )
                self.assertIn("Шаг 2 из 4", html)
                self.assertEqual(self.client.get("/draft").json["draft"]["season"], "winter")
                home = self.client.get(url, follow_redirects=True)
                self.assertIn('value="start"', home.get_data(as_text=True))
                self.assertEqual(home.request.query_string, b"")
                self.assertEqual(self.client.get("/draft").json["draft"], {})
                self.assertIn('value="start"', self.submit_wizard(action="skip", step="4"))
                self.assertIn("Шаг 1 из 4", self.submit_wizard(action="start"))

    def test_wizard_buttons_edit_summary_and_reload_result(self) -> None:
        self.submit_wizard(action="start")
        self.assertIn("Шаг 1 из 4", self.submit_wizard(action="next", step="4"))
        self.assertIn("Выберите сезон поездки", self.submit_wizard(action="next", step="1"))
        self.submit_wizard(action="skip", step="1")
        self.assertIn("Шаг 1 из 4", self.submit_wizard(action="back", step="2"))
        for step in ("1", "2", "3"):
            self.submit_wizard(action="skip", step=step)
        summary = self.submit_wizard(action="summary", step="4", companions="solo", insurance="yes")
        self.assertIn("<h1>Сводка</h1>", summary)
        self.assertNotIn("?step=", summary)
        self.assertIn("Шаг 4 из 4", self.submit_wizard(edit_step="4"))
        self.submit_wizard(action="summary", step="4", companions="family", insurance="yes")
        with patch("app.save_consultation_session") as save:
            self.assertIn("<h1>Рекомендация</h1>", self.submit_wizard(action="final"))
            self.assertIn('value="start"', self.client.get("/").get_data(as_text=True))
            self.assertIn('value="start"', self.submit_wizard(action="final"))
            save.assert_called_once()
            self.assertEqual(save.call_args.args[0]["input"]["companions"], "family")
        self.assertEqual(self.client.get("/draft").json["draft"], {})

    def test_reload_from_summary_with_csrf_enabled(self) -> None:
        self.app.config["WTF_CSRF_ENABLED"] = True
        home = self.client.get("/").get_data(as_text=True)
        match = re.search(r'name="csrf_token"[^>]*value="([^"]+)"', home)
        self.assertIsNotNone(match)
        token = match.group(1)
        self.submit_wizard(action="start", csrf_token=token)
        for step in ("1", "2", "3", "4"):
            html = self.submit_wizard(action="skip", step=step, csrf_token=token)
        self.assertIn("<h1>Сводка</h1>", html)
        self.assertIn('value="start"', self.client.get("/").get_data(as_text=True))
        self.assertEqual(self.client.get("/draft").json["draft"], {})

    def test_index_get_returns_page(self) -> None:
        response = self.client.get("/")
        self.assertEqual(response.status_code, 200)
        self.assertIn("Консультант по путешествиям", response.get_data(as_text=True))

    def test_final_shows_matched_rule_count(self) -> None:
        cases = (
            ({"season": "autumn", "climate": "warm", "hobby": "food", "travel_type": "mixed"}, 3),
            ({}, 0),
        )
        with patch("app.save_consultation_session"):
            for facts, expected_count in cases:
                with self.subTest(facts=facts):
                    response = self.finish_with_facts(facts)
                    self.assertEqual(response.status_code, 200)
                    self.assertIn(
                        f"Найдено правил: {expected_count}</p>", response.get_data(as_text=True)
                    )

    def test_final_passes_image_category_separately_from_tour_details(self) -> None:
        recommendation = Recommendation(text="Прогулка по городу", kind="tour", image_category="city")
        rule = RuleMetadata(
            name="city-walk",
            priority=10,
            recommendation=recommendation.text,
            conditions=(),
            recommendation_extra=recommendation,
        )
        self.app.extensions["expert_engine"] = build_engine_from_metadata([rule])
        with patch("app.render_template", wraps=render_template) as render, patch(
            "app.save_consultation_session"
        ):
            response = self.finish_with_facts({})

        self.assertEqual(response.status_code, 200)
        context = render.call_args.kwargs
        self.assertEqual(context["image_category"], "city")
        self.assertEqual(context["recommendation_text"], recommendation.text)
        self.assertEqual(context["recommendation_extra"], {"kind": "tour"})

    def test_final_resolves_image_url_from_selected_rule(self) -> None:
        cases = (
            ({"climate": "warm", "season": "summer"}, "sea.webp", "Песчаный пляж у бирюзового моря"),
            (
                {"climate": "cold", "season": "winter", "travel_type": "active"},
                "mountain.webp",
                "Заснеженные вершины над горным озером",
            ),
            ({"hobby": "museum"}, "city.webp", "Городская набережная с домами и башнями"),
            ({"travel_type": "eco"}, "nature.webp", "Река среди зелёных холмов и деревьев"),
            ({}, "recommendation-cover.svg", "Морской берег и горы в солнечный день"),
        )
        for facts, filename, alt in cases:
            with self.subTest(filename=filename), TemporaryDirectory() as temp_dir:
                session_dir = Path(temp_dir)
                with patch("app.session_store.get_consultation_dir", return_value=session_dir):
                    response = self.finish_with_facts(facts)
                self.assertEqual(response.status_code, 200)
                covers = RecommendationCoverParser(response.get_data(as_text=True)).covers
                image_url = f"/static/images/{filename}"
                self.assertEqual(covers, [(image_url, alt)])
                with self.client.get(image_url) as image:
                    self.assertEqual(image.status_code, 200)
                    self.assertTrue(image.mimetype.startswith("image/"))

                (session_file,) = session_dir.glob("consultation_*.json")
                saved = json.loads(session_file.read_text(encoding="utf-8"))
                category = None if filename == "recommendation-cover.svg" else Path(filename).stem
                self.assertEqual(saved["image_category"], category)
                self.assertNotIn(image_url, saved["recommendation"])

    def test_text_result_renders_city_cover(self) -> None:
        with self.app.test_request_context():
            html = render_template(
                "index.html",
                recommendation_text="Городская экскурсия",
                **_recommendation_image_context("city"),
            )
        self.assertEqual(
            RecommendationCoverParser(html).covers,
            [("/static/images/city.webp", "Городская набережная с домами и башнями")],
        )

    def test_incomplete_image_context_renders_default_cover(self) -> None:
        cases = (
            {},
            {"recommendation_image_url": "/static/images/city.webp"},
            {"recommendation_image_alt": "Городская набережная с домами и башнями"},
        )
        expected = ("/static/images/recommendation-cover.svg", "Морской берег и горы в солнечный день")
        with self.app.test_request_context():
            for context in cases:
                with self.subTest(context=context):
                    html = render_template("index.html", recommendation_text="Поездка", **context)
                    self.assertEqual(RecommendationCoverParser(html).covers, [expected])

    def test_unknown_image_category_uses_default_cover(self) -> None:
        with self.app.test_request_context():
            for category in ("desert", ["sea"]):
                with self.subTest(category=category):
                    context = _recommendation_image_context(category)
                    self.assertIsNone(context["image_category"])
                    self.assertEqual(
                        context["recommendation_image_url"], "/static/images/recommendation-cover.svg"
                    )
                    self.assertEqual(context["recommendation_image_alt"], "Морской берег и горы в солнечный день")

    def test_prototype_results_use_selected_rule_image_urls(self) -> None:
        with patch("app.render_template", wraps=render_template) as render:
            response = self.client.get("/test?run_tests=1")

        self.assertEqual(response.status_code, 200)
        scenarios = render.call_args.kwargs["scenarios"]
        expected = {
            "warm-relax-premium": "/static/images/sea.webp",
            "winter-active-ski": "/static/images/mountain.webp",
        }
        for direction in ("forward", "backward"):
            with self.subTest(direction=direction):
                results = [scenario[direction] for scenario in scenarios]
                self.assertEqual(
                    {result["selected_rule"]: result["recommendation_image_url"] for result in results},
                    expected,
                )

    def test_index_post_builds_recommendation_and_saves_session(self) -> None:
        post_data = {
            "departure_city": "Екатеринбург",
            "season": "summer",
            "hobby": "museum",
            "budget_rub": "130000",
            "trip_days": "10",
            "climate": "warm",
            "travel_type": "relax",
            "companions": "couple",
            "service_level": "premium",
            "visa_mode": "visa_ready",
            "insurance": "yes",
            "notes": "Без пересадок",
        }

        with patch("app.save_consultation_session") as save_mock:
            response = self.finish_with_facts(post_data)

        html = response.get_data(as_text=True)
        self.assertEqual(response.status_code, 200)
        save_mock.assert_called_once()
        saved_payload = save_mock.call_args.args[0]
        self.assertIn("пляжный отдых", saved_payload["recommendation"].lower())
        self.assertIn(saved_payload["recommendation"], html)
        self.assertEqual(saved_payload["image_category"], "sea")
        self.assertIn("explain", saved_payload)
        self.assertIn("forward", saved_payload["explain"])
        self.assertIn("backward", saved_payload["explain"])
        self.assertIn("steps", saved_payload["explain"]["forward"])
        self.assertIn("matched_rules", saved_payload["explain"]["backward"])
        self.assertIn("proof", saved_payload["explain"]["backward"])
        self.assertEqual(
            saved_payload["explain"]["forward"]["selected_rule"],
            "warm-relax-premium",
        )
        self.assertEqual(saved_payload["explain"]["backward"]["goal"], "*")
        self.assertEqual(
            saved_payload["explain"]["backward"]["selected_rule"],
            "warm-relax-premium",
        )

    def test_test_route_returns_forward_and_backward_matches(self) -> None:
        response = self.client.get("/test")
        html = response.get_data(as_text=True)

        self.assertEqual(response.status_code, 200)
        self.assertIn("Тестирование прототипа продукционной системы", html)
        self.assertIn("Запустить демонстрационные тесты", html)
        self.assertIn("Что будет показано после запуска", html)
        self.assertIn("Пример 1. Летний премиальный отдых для пары", html)
        self.assertIn("Пример 2. Зимний активный тур для компании друзей", html)

    def test_test_route_run_tests_shows_rule_chains(self) -> None:
        response = self.client.get("/test?run_tests=1")
        html = response.get_data(as_text=True)

        self.assertEqual(response.status_code, 200)
        self.assertIn("Прямой вывод", html)
        self.assertIn("Обратный вывод", html)
        self.assertIn("Производительность", html)
        self.assertIn("Подробная цепочка прямого вывода", html)
        self.assertIn("Подробная цепочка обратного вывода", html)
        self.assertIn("51+ шагов", html)
        self.assertIn("2+ прохода", html)
        self.assertIn("warm-relax-premium", html)
        self.assertIn("winter-active-ski", html)


if __name__ == "__main__":
    unittest.main()
