from __future__ import annotations

import os
from collections.abc import Mapping
from datetime import datetime, timezone
from threading import Lock

from flask import (
    Flask, Response, jsonify, make_response, redirect, render_template, request, session, url_for,
)
from flask_wtf.csrf import CSRFProtect
from werkzeug.datastructures import MultiDict

from app.forms import (
    LandingForm,
    SUBMIT_FIELD_NAME,
    VISIBLE_FORM_FIELDS,
    get_evaluation_input,
    get_session_input,
)
from app.knowledge import TRAVEL_FACTS
from app.prototype_testing import (
    build_prototype_testing_context,
    get_prototype_scenario_previews,
)
from app.rules import (
    DEFAULT_RULE_NAME,
    EvaluationResult,
    Recommendation,
    TravelRuleEngine,
    init_rule_engine,
)
from app.session_store import get_consultation_dir, save_consultation_session

csrf = CSRFProtect()

_RECOMMENDATION_IMAGES = {
    "sea": ("images/sea.webp", "Песчаный пляж у бирюзового моря"),
    "mountain": ("images/mountain.webp", "Заснеженные вершины над горным озером"),
    "city": ("images/city.webp", "Городская набережная с домами и башнями"),
    "nature": ("images/nature.webp", "Река среди зелёных холмов и деревьев"),
    None: ("images/recommendation-cover.svg", "Морской берег и горы в солнечный день"),
}

WIZARD_STEPS = (
    {
        "name": "context",
        "label": "Контекст",
        "description": "Когда, где и как вы хотите путешествовать",
        "fields": ("season", "climate", "visa_mode"),
    },
    {
        "name": "motivation",
        "label": "Мотивация",
        "description": "Что для вас важно в поездке",
        "fields": ("travel_type", "hobby"),
    },
    {
        "name": "resources",
        "label": "Ресурсы",
        "description": "Бюджет, время и уровень комфорта",
        "fields": ("budget_rub", "trip_days", "service_level"),
    },
    {
        "name": "company",
        "label": "Компания",
        "description": "С кем вы путешествуете и страхование",
        "fields": ("companions", "insurance"),
    },
)


def validate_current_step(form: LandingForm, step: int) -> list[str]:
    errors: list[str] = []
    if step < 1 or step > 4:
        errors.append("Неверный шаг формы")
        return errors
    step_data = WIZARD_STEPS[step - 1]
    for field_name in step_data["fields"]:
        field = getattr(form, field_name, None)
        if field is None:
            continue
        if not field.validate(form):
            errors.extend(field.errors)
    return errors


def merge_step_into_draft(form: LandingForm, step: int, draft: dict) -> dict:
    step_data = WIZARD_STEPS[step - 1]
    updated = draft.copy()
    for field_name in step_data["fields"]:
        field = getattr(form, field_name, None)
        if field is None:
            continue
        value = field.data
        if value is None or value == "":
            updated.pop(field_name, None)
        else:
            updated[field_name] = value
    return updated


def mark_skipped(draft: dict, step: int) -> dict:
    updated = draft.copy()
    skipped = list(updated.get("_skipped", []))
    if step not in skipped:
        skipped.append(step)
    updated["_skipped"] = skipped
    return updated


def unskip(draft: dict, step: int) -> dict:
    updated = draft.copy()
    skipped = list(updated.get("_skipped", []))
    if step in skipped:
        skipped.remove(step)
    if skipped:
        updated["_skipped"] = skipped
    else:
        updated.pop("_skipped", None)
    return updated


def get_step_fields(step: int) -> tuple:
    step_data = WIZARD_STEPS[step - 1]
    return tuple(spec for spec in VISIBLE_FORM_FIELDS if spec.name in step_data["fields"])


def _recommendation_image_context(category: object) -> dict[str, str | None]:
    if not isinstance(category, str) or category not in _RECOMMENDATION_IMAGES:
        category = None
    filename, alt = _RECOMMENDATION_IMAGES[category]
    return {
        "image_category": category,
        "recommendation_image_url": url_for("static", filename=filename),
        "recommendation_image_alt": alt,
    }


def _recommendation_context(
    engine: TravelRuleEngine,
    selected_rule: str,
) -> dict[str, object]:
    metadata = engine.engine.rule_metadata.get(selected_rule)
    recommendation = metadata.recommendation_extra if metadata else None
    return {
        "recommendation_extra": _recommendation_extra(recommendation),
        **_recommendation_image_context(recommendation.image_category if recommendation else None),
    }


def _recommendation_extra(recommendation: Recommendation | None) -> dict[str, str | int] | None:
    if recommendation is None:
        return None

    extra_fields = {
        field: value
        for field in ("kind", "destination", "price_from", "duration_days", "source_url")
        if (value := getattr(recommendation, field)) is not None
    }
    return extra_fields or None


def create_app() -> Flask:
    app = Flask(__name__)
    app.add_template_global(_recommendation_image_context, "recommendation_image_context")
    app.config["SECRET_KEY"] = os.getenv("SECRET_KEY", "dev-local-secret")
    app.config["DEBUG"] = False
    app.config["WTF_CSRF_ENABLED"] = True

    csrf.init_app(app)
    init_rule_engine(app)
    get_consultation_dir()
    # Forward inference resets mutable state on the shared engine.
    evaluation_lock = Lock()

    def _get_draft_preview(form: LandingForm) -> dict:
        facts = {
            slot: value
            for slot, value in get_evaluation_input(form).items()
            if value is not None and value != ""
        }
        engine = app.extensions["expert_engine"]
        if not isinstance(engine, TravelRuleEngine):
            return {}
        with evaluation_lock:
            result = engine.evaluate(facts, explain=True)
        if not isinstance(result, EvaluationResult):
            return {}
        return {
            "filled_slots": list(facts),
            "matched_rules": [name for name in result.matched_rules if name != DEFAULT_RULE_NAME],
        }

    def show_wizard(position: int | str, **view_data: object) -> Response:
        session["wizard_position"] = position
        # The redirected GET may display this view once. Reload starts a new consultation.
        session["pending_wizard_view"] = view_data
        return redirect(url_for("index"), code=303)

    def finish_consultation(form: LandingForm) -> Response:
        engine = app.extensions["expert_engine"]
        if not isinstance(engine, TravelRuleEngine):
            return show_wizard("summary")
        evaluation_input = get_evaluation_input(form)
        with evaluation_lock:
            evaluation_result = engine.evaluate(evaluation_input, explain=True)
        if not isinstance(evaluation_result, EvaluationResult):
            return show_wizard("summary")

        recommendation_text = evaluation_result.recommendation
        recommendation_context = _recommendation_context(engine, evaluation_result.selected_rule)
        backward_result = engine.backward(goal="*", known_facts=evaluation_input, explain=True)
        save_consultation_session(
            {
                "created_at_utc": datetime.now(timezone.utc).isoformat(),
                "input": get_session_input(form),
                "recommendation": recommendation_text,
                "recommendation_extra": recommendation_context["recommendation_extra"],
                "image_category": recommendation_context["image_category"],
                "explain": {
                    "forward": {
                        "matched_rules": list(evaluation_result.matched_rules),
                        "selected_rule": evaluation_result.selected_rule,
                        "elapsed_ms": evaluation_result.elapsed_ms,
                        "passes": evaluation_result.passes,
                        "steps": list(evaluation_result.steps),
                    },
                    "backward": {
                        "goal": backward_result.goal,
                        "achieved": backward_result.achieved,
                        "selected_rule": backward_result.selected_rule,
                        "matched_rules": list(backward_result.matched_rules),
                        "recommendation": backward_result.recommendation,
                        "elapsed_ms": backward_result.elapsed_ms,
                        "passes": backward_result.passes,
                        "steps": list(backward_result.steps),
                        "proof": backward_result.proof,
                    },
                },
            }
        )
        session.pop("draft", None)
        return show_wizard(
            "final",
            selected_rule=evaluation_result.selected_rule,
            matched_rule_count=sum(name != DEFAULT_RULE_NAME for name in evaluation_result.matched_rules),
        )

    @app.get("/")
    def index() -> Response:
        if request.method == "HEAD":
            return Response()
        view = session.pop("pending_wizard_view", None)
        if view is None or request.args:
            session.pop("draft", None)
            session.pop("wizard_position", None)
            if request.args:
                return redirect(url_for("index"), code=303)
            view = {}

        position = session.get("wizard_position", "landing")
        step = position if isinstance(position, int) else 1
        invalid_fields = view.get("invalid_fields")
        form = LandingForm(
            formdata=MultiDict(invalid_fields) if invalid_fields is not None else None,
            data=session.get("draft", {}),
        )
        if invalid_fields is not None:
            validate_current_step(form, step)

        context = {}
        if position == "summary":
            context["preview"] = _get_draft_preview(form)
        elif position == "final":
            engine = app.extensions["expert_engine"]
            rule = view["selected_rule"]
            context.update(_recommendation_context(engine, rule))
            context["recommendation_text"] = engine.engine.rule_metadata[rule].recommendation
            context["matched_rule_count"] = view["matched_rule_count"]

        html = render_template(
            "index.html",
            form=form,
            visible_fields=VISIBLE_FORM_FIELDS,
            step_fields=get_step_fields(step),
            submit_field_name=SUBMIT_FIELD_NAME,
            wizard_step=step,
            wizard_steps=WIZARD_STEPS,
            wizard_action="step" if isinstance(position, int) else position,
            **context,
        )
        response = make_response(html)
        response.cache_control.no_store = True
        return response

    @app.post("/")
    def navigate_wizard() -> Response:
        action = request.form.get("action", "next")
        if action == "start":
            session.pop("draft", None)
            return show_wizard(1)

        position = session.get("wizard_position")
        draft = session.get("draft", {})
        if position == "summary":
            edit_step = request.form.get("edit_step", type=int)
            if edit_step is not None and 1 <= edit_step <= len(WIZARD_STEPS):
                return show_wizard(edit_step)
            if action == "final":
                return finish_consultation(LandingForm(formdata=None, data=draft))
            return show_wizard("summary")

        if not isinstance(position, int):
            return redirect(url_for("index"), code=303)
        if request.form.get("step", type=int) != position:
            return show_wizard(position)
        if action == "back":
            return show_wizard(max(1, position - 1))

        if action == "skip":
            session["draft"] = mark_skipped(draft, position)
        elif action in ("next", "summary"):
            form = LandingForm(data=draft)
            if validate_current_step(form, position):
                fields = WIZARD_STEPS[position - 1]["fields"]
                submitted = {name: request.form[name] for name in fields if name in request.form}
                return show_wizard(position, invalid_fields=submitted)
            session["draft"] = unskip(merge_step_into_draft(form, position, draft), position)
        else:
            return show_wizard(position)

        return show_wizard(position + 1 if position < len(WIZARD_STEPS) else "summary")

    @app.route("/draft", methods=["GET", "POST"])
    def consultation_draft() -> Response | tuple[Response, int]:
        draft = session.get("draft", {})
        if request.method != "POST":
            return jsonify(draft=draft)

        submitted = request.get_json() if request.is_json else request.form
        if not isinstance(submitted, Mapping):
            return jsonify(error="Ожидается объект с полями формы."), 400

        changes: dict[str, str | None] = {}
        errors: dict[str, list[str]] = {}
        for spec in VISIBLE_FORM_FIELDS:
            if spec.name not in submitted:
                continue
            value = submitted[spec.name]
            if value is None or value == "":
                changes[spec.name] = None
            elif isinstance(value, str) or type(value) is int:
                changes[spec.name] = str(value)
            else:
                errors[spec.name] = ["Ожидается строка или целое число."]

        form = LandingForm(formdata=None, data=changes, meta={"csrf": False})
        updated = draft.copy()
        for name, value in changes.items():
            if value is None:
                updated.pop(name, None)
                continue
            field = form[name]
            if field.validate(form):
                updated[name] = field.data
            else:
                errors[name] = list(field.errors)

        if errors:
            return jsonify(draft=draft, errors=errors), 400
        if updated != draft:
            session["draft"] = updated
        return jsonify(draft=updated)

    @app.get("/draft/preview")
    def draft_preview() -> Response | tuple[Response, int]:
        engine = app.extensions["expert_engine"]
        if not isinstance(engine, TravelRuleEngine):
            return jsonify(error="Движок рекомендаций недоступен."), 503

        form = LandingForm(formdata=None, data=session.get("draft", {}), meta={"csrf": False})
        facts = {
            slot: value
            for slot, value in get_evaluation_input(form).items()
            if value is not None and value != ""
        }
        with evaluation_lock:
            result = engine.evaluate(facts, explain=True)
        if not isinstance(result, EvaluationResult):
            return jsonify(error="Движок рекомендаций недоступен."), 503

        return jsonify(
            filled_slots=list(facts),
            matched_rules=[name for name in result.matched_rules if name != DEFAULT_RULE_NAME],
        )

    @app.route("/test", methods=["GET"])
    def test_route() -> str:
        run_tests = request.args.get("run_tests") == "1"
        engine = app.extensions["expert_engine"]
        scenario_previews = get_prototype_scenario_previews()
        if not isinstance(engine, TravelRuleEngine):
            return render_template(
                "test.html",
                engine_error=True,
                run_tests=run_tests,
                scenario_previews=scenario_previews,
            )

        test_context = {}
        if run_tests:
            with evaluation_lock:
                test_context = build_prototype_testing_context(engine)
            for scenario in test_context["scenarios"]:
                forward = scenario["forward"]
                forward["recommendation_text"] = forward["recommendation"]
                for result in (forward, scenario["backward"]):
                    if result["selected_rule"] is not None:
                        result.update(_recommendation_context(engine, result["selected_rule"]))

        return render_template(
            "test.html",
            engine_error=False,
            run_tests=run_tests,
            rules_count=engine.rules_count(),
            scenario_previews=scenario_previews,
            **test_context,
        )

    return app
