"""One file is enough: current customers in the training file get honest scores."""

import os

import numpy as np
import pandas as pd

from app.db.models import ProjectPrediction, TrainedModel
from app.ml.model_loader import load_routed_model
from app.services.project.training import UNSEEN_SCORES
from tests.test_routine import gym  # noqa: F401  (fixture)


def _model(api, path):
    with api.Session() as db:
        project_id = path.rsplit("/", 1)[-1]
        trained = db.query(TrainedModel).filter_by(project_id=project_id, is_active=True).one()
        return trained.model_path


def _risks(api, run_id):
    with api.Session() as db:
        rows = db.query(ProjectPrediction).filter_by(scoring_run_id=run_id).all()
        return {p.entity_id: p.probability for p in rows}


def test_training_keeps_a_score_from_models_that_never_saw_each_row(api, gym):
    saved = pd.read_parquet(os.path.join(_model(api, gym["path"]), UNSEEN_SCORES))
    df = gym["df"]
    # Only training rows are kept; calibration and test rows were never seen anyway
    assert 0.4 * len(df) < len(saved) < 0.8 * len(df)
    assert saved["row"].is_unique and saved["row"].between(0, len(df) - 1).all()


def test_customers_in_the_first_file_get_honest_scores(api, gym):
    path, df = gym["path"], gym["df"]
    found = api.call("GET", f"{path}/first-file")
    assert found["id_guess"] == "member"
    assert "left" not in found["columns"]
    stayed = df[df["left"] == "No"]
    assert found["still_customers"] == len(stayed)

    run = api.call("POST", f"{path}/lists/from-first-file", json={"holdout_fraction": 0.1})
    risks = _risks(api, run["id"])
    # Nobody who already left is on the list, and everyone still here is
    assert set(risks) == set(stayed["member"])
    assert any(f"{len(df) - len(stayed):,} customers in this file already left" in w for w in run["warnings"])
    assert not any("learned from" in w for w in run["warnings"])

    # For training rows the list uses the honest score, not the final model's
    model_path = _model(api, path)
    model = load_routed_model(model_path)
    saved = pd.read_parquet(os.path.join(model_path, UNSEEN_SCORES))
    learned = df.iloc[saved["row"]].reset_index(drop=True)
    staying = (learned["left"] == "No").to_numpy()
    honest = np.array([u.prediction for u in model.uncertainty_from_outputs(saved.drop(columns="row").to_numpy())])
    ids = learned["member"].to_numpy()
    listed = np.array([risks[i] for i in ids[staying]])
    assert np.allclose(listed, honest[staying])

    # The bias being fixed: the final model rates people it learned from as too safe
    from app.ml.pipelines.feature_pipeline import FeatureTransformer

    transformer = FeatureTransformer()
    transformer.load(model_path)
    features = [c for c in df.columns if c not in ("left", "member")]
    naive = model.predict_proba(transformer.transform(learned.loc[staying, features]))
    assert naive.mean() < honest[staying].mean()


def test_uploading_the_same_file_works_too(api, gym):
    path, df = gym["path"], gym["df"]
    run = api.upload(f"{path}/lists", df, id_column="member")
    assert run["n_scored"] == int((df["left"] == "No").sum())
    assert not any("learned from" in w for w in run["warnings"])


def test_models_without_honest_scores_say_so(api, gym):
    path, df = gym["path"], gym["df"]
    os.remove(os.path.join(_model(api, path), UNSEEN_SCORES))
    run = api.call("POST", f"{path}/lists/from-first-file", json={})
    assert any("Train Knowa again" in w for w in run["warnings"])
