"""Case and batch scoring."""

from __future__ import annotations

import os
from typing import Any, Optional

import pandas as pd

from app.db.models import CustomAction, Project, ProjectPrediction, TrainedModel
from app.services.project.base import ProjectServiceBase, _json_safe


class ScoringMixin(ProjectServiceBase):
    def predict(
        self,
        project_id: str,
        features: dict[str, Any],
        entity_id: Optional[str] = None,
        include_explanations: bool = True,
        include_recommendations: bool = True,
        *,
        persist: bool = True,
        source: str = "api",
    ) -> dict[str, Any]:
        """Make prediction for a project.

        Args:
            persist: When False (what-if/sim), do not write ProjectPrediction rows.
            source: Provenance tag for response/metadata (api|batch|simulation).
        """
        from app.ml.model_loader import load_routed_model, detect_strategy
        from app.ml.explainers.case_explainer import CaseExplainer
        from app.ml.feature_validation import validate_required_features
        
        project = self.get_project(project_id)
        if not project or project.status not in ["trained", "ready", "training"]:
            raise ValueError("Project not found or not trained")
        
        trained_model = self.get_active_model(project_id)
        if not trained_model:
            raise ValueError("No trained model available")

        # P0: reject incomplete inputs (no silent zero-impute scoring)
        blank_features = validate_required_features(
            features, project.feature_columns or [], allow_blank=True
        )
        
        is_regression = project.problem_type == "regression"
        
        # Load model (foundation or ensemble per route_meta)
        model = load_routed_model(
            trained_model.model_path,
            problem_type=project.problem_type,
        )
        routing_strategy = detect_strategy(trained_model.model_path)

        # Prefer train-safe FeatureTransformer; fallback to feature_config
        from app.ml.pipelines.feature_pipeline import FeatureTransformer

        ft_path = os.path.join(trained_model.model_path, "feature_transformer.joblib")
        if os.path.exists(ft_path):
            transformer = FeatureTransformer()
            transformer.load(trained_model.model_path)
            raw_df = pd.DataFrame([{c: features.get(c) for c in project.feature_columns}])
            feature_df = transformer.transform(raw_df)
        else:
            feature_df = pd.DataFrame([features])
            if project.feature_config:
                for col, config in project.feature_config.items():
                    if col.startswith("_"):
                        continue
                    if col in feature_df.columns and isinstance(config, dict):
                        if config.get("type") == "categorical":
                            categories = config.get("categories", [])
                            value = feature_df[col].iloc[0]
                            code_map = config.get("code_map")
                            if code_map and str(value) in code_map:
                                feature_df[col] = code_map[str(value)]
                            elif value in categories:
                                feature_df[col] = categories.index(value)
                            else:
                                feature_df[col] = -1
            for col in project.feature_columns:
                if col not in feature_df.columns:
                    feature_df[col] = 0
            # align to model feature names if present
            if getattr(model, "feature_names", None):
                for col in model.feature_names:
                    if col not in feature_df.columns:
                        feature_df[col] = 0
                feature_df = feature_df[model.feature_names]
            else:
                feature_df = feature_df[[c for c in project.feature_columns if c in feature_df.columns]]
        
        # Point estimate + conformal interval + abstention (Phase 1a)
        uncertainty = model.predict_with_uncertainty(feature_df)[0]
        confidence_interval = uncertainty.as_interval_dict()
        low_confidence = uncertainty.low_confidence
        abstention_reason = uncertainty.abstention_reason
        confidence = float(model.get_confidence(feature_df)[0])
        if low_confidence:
            confidence = min(confidence, 0.5)

        if is_regression:
            predicted_value = float(uncertainty.prediction)
            result = {
                "predicted_value": predicted_value,
                "confidence": confidence,
                "target": project.target_description,
                "problem_type": "regression",
                "confidence_interval": confidence_interval,
                "low_confidence": low_confidence,
                "abstention_reason": abstention_reason,
                "model_disagreement": uncertainty.disagreement,
                "routing_strategy": routing_strategy,
                "model_backend": getattr(model, "backend", "ensemble"),
            }
        else:
            probability = float(uncertainty.prediction)
            risk_level = self._get_risk_level(probability)
            result = {
                "probability": probability,
                "confidence": confidence,
                "risk_level": risk_level,
                "target": project.target_description,
                "routing_strategy": routing_strategy,
                "model_backend": getattr(model, "backend", "ensemble"),
                "problem_type": "classification",
                "confidence_interval": confidence_interval,
                "low_confidence": low_confidence,
                "abstention_reason": abstention_reason,
                "model_disagreement": uncertainty.disagreement,
            }
        
        # Phase 2: SHAP + LIME + Explanation Consistency on routed model
        shap_values = None
        top_factors = None
        if include_explanations and not is_regression:
            try:
                training_path = os.path.join(trained_model.model_path, "training_data.parquet")
                if not os.path.exists(training_path):
                    raise FileNotFoundError("training_data.parquet missing — retrain project")
                training_data = pd.read_parquet(training_path)
                # Align background to model feature names
                if getattr(model, "feature_names", None):
                    for col in model.feature_names:
                        if col not in training_data.columns:
                            training_data[col] = 0
                    training_data = training_data[model.feature_names]

                outcome = (
                    project.target_description
                    or project.target_column
                    or "the outcome"
                )
                case = CaseExplainer().explain(
                    model,
                    feature_df,
                    training_data,
                    raw_features=features,
                    outcome_label=str(outcome).lower(),
                    positive_label=str(project.target_positive_label or "Yes"),
                    negative_label="No",
                    top_k=5,
                )
                top_factors = case.get("top_factors") or []
                shap_values = {
                    f["feature"]: f.get("impact")
                    for f in (case.get("shap") or {}).get("top_features") or []
                }
                result["explanations"] = {
                    "shap": case.get("shap"),
                    "lime": case.get("lime"),
                    "consistency": case.get("consistency"),
                    "drivers": case.get("drivers"),
                    "all_factors": case.get("all_factors"),
                    "methods_available": case.get("methods_available"),
                    "degraded": case.get("degraded"),
                    "errors": case.get("errors"),
                }
                result["explanation_consistency"] = case.get("consistency")

                # B4: flag confounded / non-intervenable drivers (scrutiny, not causal fact)
                try:
                    from app.ml.blindspot import annotate_drivers, detect_blindspots

                    blindspots = detect_blindspots(
                        top_factors=top_factors,
                        features=features,
                        feature_config=project.feature_config,
                        consistency=case.get("consistency"),
                        training_data=_with_target(
                            training_data, trained_model.model_path, project.target_column
                        ),
                        target_column=project.target_column,
                        target_positive_label="1",  # saved targets are encoded 0/1
                        outcome_label=str(outcome),
                    )
                    result["blindspots"] = blindspots
                    result["blindspot_warnings"] = blindspots.get("warnings") or []
                    if result["explanations"].get("drivers"):
                        result["explanations"]["drivers"] = annotate_drivers(
                            result["explanations"]["drivers"], blindspots
                        )
                    top_factors = annotate_drivers(top_factors, blindspots)
                except Exception:
                    result["blindspot_warnings"] = []
            except Exception as e:
                result["explanations"] = {"error": str(e), "degraded": True}
        
        # Phase 3: business insight brief from drivers + trust context
        insights = []
        insight_brief = None
        if top_factors and include_explanations and not is_regression:
            from app.insights.nlp_generator import InsightGenerator
            from app.ml.soft_range import interval_is_soft

            soft = interval_is_soft(
                point=float(result.get("probability", 0.5)),
                lower=float(confidence_interval.get("lower", 0)),
                upper=float(confidence_interval.get("upper", 1)),
                low_confidence=bool(low_confidence),
                is_regression=False,
            )
            outcome = (
                project.target_description
                or project.target_column
                or "the outcome"
            )
            brief = InsightGenerator().generate_case_insights(
                drivers=top_factors,
                probability=float(result.get("probability", 0.5)),
                features=features,
                outcome_label=str(outcome),
                consistency=result.get("explanation_consistency"),
                low_confidence=bool(low_confidence),
                soft_range=bool(soft.get("is_soft")),
            )
            insight_brief = brief
            insights = brief.get("insights") or []
            result["insights"] = insights
            action_context = brief.get("action_context") or {}
            # Soft-rerank primary lever away from blindspot-flagged drivers
            preferred = (result.get("blindspots") or {}).get("preferred_primary_feature")
            if preferred and action_context.get("primary_lever"):
                cur = (action_context.get("primary_lever") or {}).get("feature")
                if cur and cur != preferred:
                    alt = next(
                        (d for d in top_factors if d.get("feature") == preferred),
                        None,
                    )
                    if alt:
                        from app.insights.feature_mapping import get_action_hint, get_feature_info

                        info = get_feature_info(preferred)
                        action_context = {
                            **action_context,
                            "primary_lever": {
                                "feature": preferred,
                                "display_name": info.get("display_name") or preferred,
                                "suggestion": get_action_hint(preferred, True),
                            },
                            "blindspot_reranked": True,
                            "previous_primary_feature": cur,
                        }
            result["insight_brief"] = {
                "headline": brief.get("headline"),
                "summary": brief.get("summary"),
                "theme_rollup": brief.get("theme_rollup"),
                "risk_factors": brief.get("risk_factors"),
                "protective_factors": brief.get("protective_factors"),
                "overall_severity": brief.get("overall_severity"),
                "trust_note": brief.get("trust_note"),
                "action_context": action_context,
            }
        
        # Get recommendations (only for classification)
        recommendations = None
        if include_recommendations and project.outcome_direction == "encourage":
            # Every catalog action is about preventing something
            result["recommendations"] = []
            result["recommendations_note"] = (
                "Suggested actions only cover outcomes you want to prevent."
            )
        elif include_recommendations and not is_regression:
            from app.ml.soft_range import interval_is_soft as _iis

            soft_info = _iis(
                point=float(result.get("probability", 0.5)),
                lower=float(confidence_interval.get("lower", 0)),
                upper=float(confidence_interval.get("upper", 1)),
                low_confidence=bool(low_confidence),
                is_regression=False,
            )
            cons = result.get("explanation_consistency") or {}
            # A7: blend historical action success into impact when available
            effectiveness = self.get_action_effectiveness(project_id)
            recommendations = self._get_recommendations(
                project_id,
                result.get("probability", 0.5),
                features,
                top_factors,
                action_context=(insight_brief or {}).get("action_context")
                if insight_brief
                else None,
                soft_case=bool(soft_info.get("is_soft")),
                low_confidence=bool(low_confidence),
                consistency_trust=cons.get("trust_level"),
                outcome_label=str(
                    project.target_description
                    or project.target_column
                    or "the outcome"
                ),
                effectiveness_data=effectiveness or None,
                project=project,
            )
            # Extract decision summary stashed on first rec
            if recommendations:
                summary = recommendations[0].pop("_decision_summary", None)
                scoring_meta = recommendations[0].pop("_scoring", None)
                for r in recommendations[1:]:
                    r.pop("_decision_summary", None)
                    r.pop("_scoring", None)
                if summary:
                    result["decision_summary"] = summary
                if scoring_meta:
                    result["recommendation_scoring"] = scoring_meta
            result["recommendations"] = recommendations
        
        result["blank_features"] = blank_features
        result["source"] = source
        result["persisted"] = False
        result["prediction_id"] = None
        if entity_id:
            result["entity_id"] = entity_id

        # Store prediction only for real (non-simulation) scoring
        if persist:
            safe_features = _json_safe(features)
            safe_shap = _json_safe(shap_values) if shap_values is not None else None
            trust_meta = {
                "confidence_interval": _json_safe(result.get("confidence_interval")),
                "abstention_reason": result.get("abstention_reason"),
                "model_disagreement": result.get("model_disagreement"),
                "low_confidence": bool(low_confidence),
            }
            # Keep interval/trust on the row so Don't-act hydrate can rebuild the spine
            if isinstance(safe_shap, dict):
                safe_shap = {**safe_shap, "_knowa_trust": trust_meta}
            elif safe_shap is None:
                safe_shap = {"_knowa_trust": trust_meta}
            else:
                safe_shap = {"_values": safe_shap, "_knowa_trust": trust_meta}
            safe_top = _json_safe(top_factors) if top_factors is not None else None
            safe_recs = _json_safe(recommendations) if recommendations is not None else None
            if is_regression:
                prediction = ProjectPrediction(
                    project_id=project_id,
                    model_version=trained_model.version,
                    entity_id=entity_id,
                    features=safe_features,
                    predicted_value=float(predicted_value) if predicted_value is not None else None,
                    confidence=float(confidence) if confidence is not None else None,
                    shap_values=safe_shap,
                    top_factors=safe_top,
                    low_confidence=bool(low_confidence),
                )
            else:
                prediction = ProjectPrediction(
                    project_id=project_id,
                    model_version=trained_model.version,
                    entity_id=entity_id,
                    features=safe_features,
                    probability=float(result["probability"]) if result.get("probability") is not None else None,
                    confidence=float(confidence) if confidence is not None else None,
                    risk_level=result["risk_level"],
                    shap_values=safe_shap,
                    top_factors=safe_top,
                    recommendations=safe_recs,
                    low_confidence=bool(low_confidence),
                )
            self.db.add(prediction)
            self.db.commit()
            self.db.refresh(prediction)
            result["prediction_id"] = prediction.id
            result["persisted"] = True
        
        return result

    def score_frame(self, project: Project, rows: pd.DataFrame) -> tuple[list[Any], TrainedModel]:
        """Score many raw rows in one pass. Every model input column must exist."""
        from app.ml.model_loader import load_routed_model
        from app.ml.pipelines.feature_pipeline import FeatureTransformer

        trained = self.get_active_model(project.id)
        if project.status not in ("trained", "ready", "training") or not trained:
            raise ValueError("Project not found or not trained")
        model = load_routed_model(trained.model_path, problem_type=project.problem_type)
        columns = list(project.feature_columns or [])
        if os.path.exists(os.path.join(trained.model_path, "feature_transformer.joblib")):
            transformer = FeatureTransformer()
            transformer.load(trained.model_path)
            return model.predict_with_uncertainty(transformer.transform(rows[columns])), trained
        # Models saved before the transformer existed
        frames = [
            self._prepare_feature_frame(project, trained, row, model)
            for row in rows[columns].to_dict(orient="records")
        ]
        return model.predict_with_uncertainty(pd.concat(frames, ignore_index=True)), trained

    def predict_batch(
        self,
        project_id: str,
        rows: list[dict[str, Any]],
        *,
        entity_ids: Optional[list[Optional[str]]] = None,
        max_rows: int = 1000,
    ) -> dict[str, Any]:
        """Score many cases for triage, without explanations and without saving."""
        from app.ml.feature_validation import (
            FeatureValidationError,
            resolve_entity_id,
            validate_required_features,
        )
        from app.ml.model_loader import detect_strategy
        from app.ml.soft_range import action_tier, interval_is_soft

        project = self.get_project(project_id)
        if not project:
            raise ValueError("Project not found or not trained")
        if not rows:
            raise ValueError("rows must be a non-empty list")
        if len(rows) > max_rows:
            raise ValueError(f"Batch size {len(rows)} exceeds max_rows={max_rows}")

        is_regression = project.problem_type == "regression"
        required = list(project.feature_columns or [])
        results: list[dict[str, Any]] = []
        valid: list[int] = []
        for i, raw in enumerate(rows):
            raw = raw or {}
            entity = entity_ids[i] if entity_ids and i < len(entity_ids) else None
            entry: dict[str, Any] = {
                "index": i,
                "entity_id": entity or resolve_entity_id(raw, row_index=i),
            }
            try:
                validate_required_features(raw, required, allow_blank=True)
                valid.append(i)
            except FeatureValidationError as e:
                entry.update(ok=False, error=e.as_detail())
            results.append(entry)

        routing = None
        if valid:
            frame = pd.DataFrame([{c: rows[i].get(c) for c in required} for i in valid])
            scores, trained = self.score_frame(project, frame)
            routing = detect_strategy(trained.model_path)
            for i, u in zip(valid, scores):
                entry = results[i]
                entry.update(
                    ok=True,
                    confidence_interval=u.as_interval_dict(),
                    low_confidence=u.low_confidence,
                    routing_strategy=routing,
                )
                if is_regression:
                    entry.update(predicted_value=u.prediction, soft_case=u.low_confidence)
                    continue
                soft = interval_is_soft(
                    point=u.prediction,
                    lower=u.lower,
                    upper=u.upper,
                    low_confidence=u.low_confidence,
                )
                entry.update(
                    probability=u.prediction,
                    risk_level=self._get_risk_level(u.prediction),
                    soft_case=bool(soft.get("is_soft")),
                    soft_reason=soft.get("reason"),
                    action_tier=action_tier(u.prediction),
                )
            if not is_regression:
                ranked = sorted((results[i] for i in valid), key=lambda r: -r["probability"])
                for rank, entry in enumerate(ranked, start=1):
                    entry["priority_rank"] = rank

        return {
            "project_id": project_id,
            "n_requested": len(rows),
            "n_scored": len(valid),
            "n_errors": len(rows) - len(valid),
            "persisted": False,
            "results": results,
        }

    def _prepare_feature_frame(
        self,
        project: Project,
        trained_model: TrainedModel,
        features: dict[str, Any],
        model,
    ) -> pd.DataFrame:
        """Encode a raw feature dict using saved FeatureTransformer or legacy config."""
        from app.ml.pipelines.feature_pipeline import FeatureTransformer

        ft_path = os.path.join(trained_model.model_path, "feature_transformer.joblib")
        if os.path.exists(ft_path):
            transformer = FeatureTransformer()
            transformer.load(trained_model.model_path)
            raw_df = pd.DataFrame([{c: features.get(c) for c in (project.feature_columns or [])}])
            return transformer.transform(raw_df)

        feature_df = pd.DataFrame([features])
        if project.feature_config:
            for col, config in project.feature_config.items():
                if col.startswith("_") or not isinstance(config, dict):
                    continue
                if col in feature_df.columns and config.get("type") == "categorical":
                    categories = config.get("categories", [])
                    value = feature_df[col].iloc[0]
                    code_map = config.get("code_map")
                    if code_map and str(value) in code_map:
                        feature_df[col] = code_map[str(value)]
                    elif value in categories:
                        feature_df[col] = categories.index(value)
                    else:
                        feature_df[col] = -1
        for col in project.feature_columns or []:
            if col not in feature_df.columns:
                feature_df[col] = 0
        if getattr(model, "feature_names", None):
            for col in model.feature_names:
                if col not in feature_df.columns:
                    feature_df[col] = 0
            return feature_df[model.feature_names]
        return feature_df[[c for c in (project.feature_columns or []) if c in feature_df.columns]]

    def _get_risk_level(self, probability: float) -> str:
        """Convert probability to risk level."""
        if probability >= 0.8:
            return "critical"
        elif probability >= 0.6:
            return "high"
        elif probability >= 0.4:
            return "medium"
        else:
            return "low"

    def _get_recommendations(
        self,
        project_id: str,
        probability: float,
        features: dict,
        top_factors: Optional[list],
        action_context: Optional[dict] = None,
        *,
        soft_case: bool = False,
        low_confidence: bool = False,
        consistency_trust: Optional[str] = None,
        outcome_label: str = "the outcome",
        effectiveness_data: Optional[dict] = None,
        project: Optional[Project] = None,
    ) -> list[dict]:
        """
        Phase 4: hybrid decision scoring.

        Uses domain action catalog (Telco default; HR attrition when detected)
        + org custom actions, ranked by final_score = α·impact + β·(1−cost) + γ·relevance,
        with Phase-3 action_context boosting relevance. A7 effectiveness_data can
        gently recalibrate impact for previously logged actions.
        """
        from app.recommendations.decision_scorer import DecisionScorer
        from app.recommendations.action_catalog import action_from_custom
        from app.recommendations.domains import detect_domain

        proj = project or self.get_project(project_id)
        domain = detect_domain(
            feature_columns=getattr(proj, "feature_columns", None) if proj else None,
            features=features,
            project_name=getattr(proj, "name", None) if proj else None,
            target_column=getattr(proj, "target_column", None) if proj else None,
            target_description=getattr(proj, "target_description", None) if proj else None,
        )

        custom_rows = self.db.query(CustomAction).filter(
            CustomAction.organization_id == self.org_id,
            CustomAction.is_active == True,
        ).all()
        custom_actions = [
            action_from_custom(
                code=a.code,
                name=a.name,
                description=a.description or "",
                estimated_cost=float(a.estimated_cost if a.estimated_cost is not None else 0),
                estimated_impact=float(
                    a.estimated_impact if a.estimated_impact is not None else 0.5
                ),
                applicable_when=a.applicable_when,
            )
            for a in custom_rows
        ]

        scorer = DecisionScorer(effectiveness_data=effectiveness_data)
        result = scorer.score_case(
            features=features or {},
            probability=float(probability),
            top_factors=top_factors or [],
            action_context=action_context,
            custom_actions=custom_actions,
            soft_case=soft_case,
            low_confidence=low_confidence,
            consistency_trust=consistency_trust,
            outcome_label=outcome_label,
            top_n=5,
            domain=domain,
        )
        recs = result.get("recommendations") or []
        if recs:
            recs[0]["_decision_summary"] = result.get("decision_summary")
            sc = result.get("scoring") or {}
            if effectiveness_data:
                sc = {**sc, "uses_feedback_effectiveness": True, "effectiveness_n_actions": len(effectiveness_data)}
            recs[0]["_scoring"] = sc
        return recs

    def _explain_stored(self, project: Project, prediction: ProjectPrediction) -> None:
        """Explain a list customer the first time someone opens them.

        Explaining every row of a large upload would take hours, and most are never read.
        """
        case = self.predict(
            project.id,
            prediction.features or {},
            entity_id=prediction.entity_id,
            persist=False,
            source="queue",
        )
        drivers = (case.get("explanations") or {}).get("drivers")
        if drivers is None:
            return
        prediction.top_factors = _json_safe(drivers)
        prediction.recommendations = _json_safe(case.get("recommendations") or [])
        self.db.commit()

    def get_prediction_case(self, project_id: str, prediction_id: str) -> dict[str, Any]:
        """Return a stored prediction shaped for the case brief / deep-links."""
        project = self.get_project(project_id)
        if not project:
            raise ValueError("Project not found")
        prediction = (
            self.db.query(ProjectPrediction)
            .filter(
                ProjectPrediction.id == prediction_id,
                ProjectPrediction.project_id == project_id,
            )
            .first()
        )
        if not prediction:
            raise ValueError("Prediction not found")
        if prediction.scoring_run_id and prediction.top_factors is None:
            self._explain_stored(project, prediction)

        is_regression = project.problem_type == "regression"
        outcome_label = project.target_description or project.target_column or "outcome"
        drivers = list(prediction.top_factors or [])
        feedback = None
        if prediction.actual_outcome:
            feedback = self._format_feedback_record(prediction, project)

        if is_regression and prediction.predicted_value is not None:
            plain = (
                f"Stored case: predicted {outcome_label} ≈ "
                f"{float(prediction.predicted_value):.4g}."
            )
        elif prediction.probability is not None:
            plain = (
                f"Stored case: about {float(prediction.probability):.0%} chance of "
                f"{outcome_label}."
            )
        else:
            plain = "Stored case opened from Priorities."

        blindspots = None
        blindspot_warnings = []
        annotated_drivers = drivers
        if drivers and not is_regression:
            from app.ml.blindspot import annotate_drivers, detect_blindspots

            # Deep-link hydrate: heuristics only (no parquet reload — keep Priorities snappy)
            blindspots = detect_blindspots(
                top_factors=drivers,
                features=prediction.features or {},
                feature_config=project.feature_config,
                consistency=None,
                training_data=None,
                target_column=project.target_column,
                target_positive_label=project.target_positive_label,
                outcome_label=str(outcome_label),
            )
            annotated_drivers = annotate_drivers(drivers, blindspots)
            blindspot_warnings = blindspots.get("warnings") or []

        # Restore conformal interval / abstention so TrustSpine matches Don't-act flags
        trust_meta = {}
        shap_blob = prediction.shap_values
        if isinstance(shap_blob, dict) and isinstance(shap_blob.get("_knowa_trust"), dict):
            trust_meta = shap_blob.get("_knowa_trust") or {}

        confidence_interval = trust_meta.get("confidence_interval")
        abstention_reason = trust_meta.get("abstention_reason")
        model_disagreement = trust_meta.get("model_disagreement")
        low_confidence = bool(prediction.low_confidence) or bool(
            trust_meta.get("low_confidence")
        )

        if confidence_interval is None and prediction.features:
            try:
                live = self.predict(
                    project_id,
                    prediction.features or {},
                    entity_id=prediction.entity_id,
                    include_explanations=False,
                    include_recommendations=False,
                    persist=False,
                    source="hydrate",
                )
                confidence_interval = live.get("confidence_interval")
                abstention_reason = abstention_reason or live.get("abstention_reason")
                model_disagreement = (
                    model_disagreement
                    if model_disagreement is not None
                    else live.get("model_disagreement")
                )
                low_confidence = low_confidence or bool(live.get("low_confidence"))
            except Exception:
                confidence_interval = None

        if confidence_interval is None and not is_regression and prediction.probability is not None:
            # Last resort: wide band so Don't-act cases don't show a fake tight spine
            from app.ml.soft_range import NEAR_FULL_WIDTH

            p = float(prediction.probability)
            if low_confidence:
                confidence_interval = {
                    "lower": 0.0,
                    "upper": min(1.0, max(NEAR_FULL_WIDTH, p + 0.35)),
                    "level": 0.9,
                    "width": min(1.0, max(NEAR_FULL_WIDTH, p + 0.35)),
                }

        soft_reason = None
        if not is_regression and prediction.probability is not None and confidence_interval:
            from app.ml.soft_range import interval_is_soft

            soft = interval_is_soft(
                point=float(prediction.probability),
                lower=float(confidence_interval.get("lower", 0)),
                upper=float(confidence_interval.get("upper", 1)),
                low_confidence=low_confidence,
                is_regression=False,
            )
            soft_reason = soft.get("reason")
            if soft.get("is_soft"):
                low_confidence = True

        return {
            "prediction_id": prediction.id,
            "scoring_run_id": prediction.scoring_run_id,
            "arm": prediction.arm,
            "planned_action_code": prediction.planned_action_code,
            "customer_value": prediction.customer_value,
            "entity_id": prediction.entity_id,
            "probability": prediction.probability,
            "predicted_value": prediction.predicted_value,
            "confidence": prediction.confidence,
            "risk_level": prediction.risk_level,
            "problem_type": project.problem_type,
            "target": outcome_label,
            "features": prediction.features or {},
            "low_confidence": low_confidence,
            "confidence_interval": confidence_interval,
            "abstention_reason": abstention_reason,
            "model_disagreement": model_disagreement,
            "soft_reason": soft_reason,
            "explanations": {
                "drivers": annotated_drivers,
                "shap": {"top_features": annotated_drivers},
            },
            "recommendations": prediction.recommendations or [],
            "feedback": feedback,
            "blindspots": blindspots,
            "blindspot_warnings": blindspot_warnings,
            "plain_summary": plain,
            "source": "history",
            "persisted": True,
            "created_at": (
                prediction.created_at.isoformat() if prediction.created_at else None
            ),
        }


def _with_target(training_data: pd.DataFrame, model_path: str, target_column: str) -> pd.DataFrame:
    """Join the saved 0/1 target back on, so segment-reversal checks can run."""
    path = os.path.join(model_path, "training_target.parquet")
    if not os.path.exists(path):
        return training_data
    target = pd.read_parquet(path)["target"].to_numpy()
    if len(target) != len(training_data):
        return training_data
    return training_data.assign(**{target_column: target})
