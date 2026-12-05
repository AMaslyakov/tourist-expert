from __future__ import annotations

import os
from collections.abc import Mapping
from dataclasses import asdict
from datetime import datetime, timezone
from threading import Lock

from flask import Flask, Response, jsonify, render_template, request, session
from flask_wtf.csrf import CSRFProtect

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
from app.rules import DEFAULT_RULE_NAME, EvaluationResult, TravelRuleEngine, init_rule_engine
from app.session_store import get_consultation_dir, save_consultation_session

csrf = CSRFProtect()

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


def normalize_step(step: int | None) -> int:
    if step is None:
        return 1
    if step < 1:
        return 1
    if step > 4:
        return 4
    return step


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


def _recommendation_extra(
    engine: TravelRuleEngine,
    selected_rule: str,
) -> dict[str, str | int] | None:
    metadata = engine.engine.rule_metadata.get(selected_rule)
    if metadata is None or metadata.recommendation_extra is None:
        return None

    extra_fields = {
        field: value
        for field, value in asdict(metadata.recommendation_extra).items()
        if field != "text" and value is not None
    }
    return extra_fields or None


def _recommendation_extra(
    engine: TravelRuleEngine,
    selected_rule: str,
) -> dict[str, str | int] | None:
    metadata = engine.engine.rule_metadata.get(selected_rule)
    if metadata is None or metadata.recommendation_extra is None:
        return None

    extra_fields = {
        field: value
        for field, value in asdict(metadata.recommendation_extra).items()
        if field != "text" and value is not None
    }
    return extra_fields or None


def create_app() -> Flask:
    app = Flask(__name__)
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

    @app.route("/", methods=["GET", "POST"])
    def index() -> str:
        if request.method == "POST":
            current_step = normalize_step(request.form.get("step", type=int))
        else:
            current_step = normalize_step(request.args.get("step", type=int))
        action = request.form.get("action", "next")
        form = LandingForm(data=session.get("draft", {}))
        
        if request.method == "POST":
            if action == "skip":
                session["draft"] = mark_skipped(session.get("draft", {}), current_step)
                next_step = current_step + 1
                if next_step > 4:
                    return render_template(
                        "index.html",
                        form=form,
                        visible_fields=VISIBLE_FORM_FIELDS,
                        step_fields=get_step_fields(current_step),
                        submit_field_name=SUBMIT_FIELD_NAME,
                        wizard_step=current_step,
                        wizard_steps=WIZARD_STEPS,
                        wizard_action="summary",
                        recommendation_text=None,
                        recommendation_extra=None,
                    )
                return render_template(
                    "index.html",
                    form=form,
                    visible_fields=VISIBLE_FORM_FIELDS,
                    step_fields=get_step_fields(next_step),
                    submit_field_name=SUBMIT_FIELD_NAME,
                    wizard_step=next_step,
                    wizard_steps=WIZARD_STEPS,
                    wizard_action="step",
                    recommendation_text=None,
                    recommendation_extra=None,
                )
            
            if action == "back":
                prev_step = current_step - 1
                if prev_step < 1:
                    prev_step = 1
                return render_template(
                    "index.html",
                    form=form,
                    visible_fields=VISIBLE_FORM_FIELDS,
                    step_fields=get_step_fields(prev_step),
                    submit_field_name=SUBMIT_FIELD_NAME,
                    wizard_step=prev_step,
                    wizard_steps=WIZARD_STEPS,
                    wizard_action="step",
                    recommendation_text=None,
                    recommendation_extra=None,
                )
            
            if action == "summary":
                preview = _get_draft_preview(form)
                return render_template(
                    "index.html",
                    form=form,
                    visible_fields=VISIBLE_FORM_FIELDS,
                    step_fields=get_step_fields(4),
                    submit_field_name=SUBMIT_FIELD_NAME,
                    wizard_step=4,
                    wizard_steps=WIZARD_STEPS,
                    wizard_action="summary",
                    preview=preview,
                    recommendation_text=None,
                    recommendation_extra=None,
                )
            
            if action == "final":
                engine = app.extensions["expert_engine"]
                if isinstance(engine, TravelRuleEngine):
                    evaluation_input = get_evaluation_input(form)
                    with evaluation_lock:
                        evaluation_result = engine.evaluate(evaluation_input, explain=True)

                    if isinstance(evaluation_result, EvaluationResult):
                        recommendation_text = evaluation_result.recommendation
                        recommendation_extra = _recommendation_extra(
                            engine, evaluation_result.selected_rule
                        )
                        backward_result = engine.backward(
                            goal="*",
                            known_facts=evaluation_input,
                            explain=True,
                        )
                        save_consultation_session(
                            {
                                "created_at_utc": datetime.now(timezone.utc).isoformat(),
                                "input": get_session_input(form),
                                "recommendation": recommendation_text,
                                "recommendation_extra": recommendation_extra,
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
                        return render_template(
                            "index.html",
                            form=form,
                            visible_fields=VISIBLE_FORM_FIELDS,
                            step_fields=get_step_fields(4),
                            submit_field_name=SUBMIT_FIELD_NAME,
                            wizard_step=4,
                            wizard_steps=WIZARD_STEPS,
                            wizard_action="final",
                            recommendation_text=recommendation_text,
                            recommendation_extra=recommendation_extra,
                        )
                preview = _get_draft_preview(form)
                return render_template(
                    "index.html",
                    form=form,
                    visible_fields=VISIBLE_FORM_FIELDS,
                    step_fields=get_step_fields(4),
                    submit_field_name=SUBMIT_FIELD_NAME,
                    wizard_step=4,
                    wizard_steps=WIZARD_STEPS,
                    wizard_action="summary",
                    preview=preview,
                    recommendation_text=None,
                    recommendation_extra=None,
                )
            
            step_errors = validate_current_step(form, current_step)
            if step_errors:
                return render_template(
                    "index.html",
                    form=form,
                    visible_fields=VISIBLE_FORM_FIELDS,
                    step_fields=get_step_fields(current_step),
                    submit_field_name=SUBMIT_FIELD_NAME,
                    wizard_step=current_step,
                    wizard_steps=WIZARD_STEPS,
                    wizard_action="step",
                    wizard_errors=step_errors,
                    recommendation_text=None,
                    recommendation_extra=None,
                )
            
            session["draft"] = merge_step_into_draft(form, current_step, session.get("draft", {}))
            
            if current_step == 4:
                preview = _get_draft_preview(form)
                return render_template(
                    "index.html",
                    form=form,
                    visible_fields=VISIBLE_FORM_FIELDS,
                    step_fields=get_step_fields(4),
                    submit_field_name=SUBMIT_FIELD_NAME,
                    wizard_step=4,
                    wizard_steps=WIZARD_STEPS,
                    wizard_action="summary",
                    preview=preview,
                    recommendation_text=None,
                    recommendation_extra=None,
                )
            
            next_step = current_step + 1
            return render_template(
                "index.html",
                form=form,
                visible_fields=VISIBLE_FORM_FIELDS,
                step_fields=get_step_fields(next_step),
                submit_field_name=SUBMIT_FIELD_NAME,
                wizard_step=next_step,
                wizard_steps=WIZARD_STEPS,
                wizard_action="step",
                recommendation_text=None,
                recommendation_extra=None,
            )
        
        wizard_action = "landing" if "step" not in request.args else "step"
        return render_template(
            "index.html",
            form=form,
            visible_fields=VISIBLE_FORM_FIELDS,
            step_fields=get_step_fields(current_step),
            submit_field_name=SUBMIT_FIELD_NAME,
            wizard_step=current_step,
            wizard_steps=WIZARD_STEPS,
            wizard_action=wizard_action,
            recommendation_text=None,
            recommendation_extra=None,
        )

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
                forward["recommendation_extra"] = _recommendation_extra(
                    engine, forward["selected_rule"]
                )

        return render_template(
            "test.html",
            engine_error=False,
            run_tests=run_tests,
            rules_count=engine.rules_count(),
            scenario_previews=scenario_previews,
            **test_context,
        )

    return app
