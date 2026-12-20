#!/usr/bin/env python
"""Set up a local demo: a login, sample CSV files and, optionally, a ready project.

    python scripts/seed_data.py                  # login and CSV files
    python scripts/seed_data.py --with-project   # also trains a model and loads a list

The customers are made up. Development only: the demo password is public.
"""

import argparse
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

import numpy as np

from app.config import get_settings
from app.database import SessionLocal, init_db
from app.db.models import User
from app.services.auth_service import AuthService
from scripts.sample_data import FEATURES, make_customers, with_outcomes

EMAIL, PASSWORD = "demo@example.com", "demo-password"


def seed_user(db) -> User:
    user = db.query(User).filter(User.email == EMAIL).first()
    if not user:
        _, user = AuthService(db).signup(
            organization_name="Demo Organization",
            organization_slug="demo",
            industry="saas",
            email=EMAIL,
            password=PASSWORD,
            name="Demo Admin",
        )
    print(f"Sign in as {EMAIL} / {PASSWORD}")
    return user


def write_samples(folder: str) -> dict:
    """History to train on, customers to score today, and how they turned out."""
    os.makedirs(folder, exist_ok=True)
    history = with_outcomes(*make_customers(3000, seed=1), seed=1)
    current, risk = make_customers(2000, seed=2, first_id=10_001)
    frames = {"history": history, "customers_now": current}
    for name, frame in frames.items():
        path = os.path.join(folder, f"{name}.csv")
        frame.to_csv(path, index=False)
        print(f"Wrote {path}")
    return {**frames, "risk": risk}


def seed_project(db, user: User, samples: dict) -> None:
    """Train a model and load one customer list through the normal services."""
    import io

    from fastapi import UploadFile

    from app.services.dataset_service import DatasetService
    from app.services.project_service import ProjectService
    from app.services.queue_service import QueueService

    org = user.organization_id
    csv = io.BytesIO(samples["history"].to_csv(index=False).encode())
    dataset = DatasetService(db, org).upload_csv(
        UploadFile(file=csv, filename="history.csv", size=len(csv.getvalue())), "Sample history"
    )
    projects = ProjectService(db, org)
    project = projects.create_project(
        name="Sample cancellations",
        dataset_id=dataset.id,
        target_column="cancelled",
        target_positive_label="Yes",
        target_description="cancelling",
        feature_columns=[*FEATURES, "age"],
    )
    print("Training a model (about a minute)...")
    projects.train_model(project.id)
    queue = QueueService(db, org)
    run = queue.create_run(
        project.id,
        samples["customers_now"],
        name="Sample list",
        id_column="customer_id",
        value_column="yearly_value",
        holdout_fraction=0.2,
        user_id=user.id,
    )
    # Outcomes in which contacting a customer really does cut their risk by 30%
    page = queue.customers(run, arm="treat", limit=1)
    treated = set()
    for offset in range(0, page["total"], 200):
        batch = queue.customers(run, arm="treat", limit=200, offset=offset)["customers"]
        treated |= {c["entity_id"] for c in batch}
    contacted = samples["customers_now"]["customer_id"].isin(treated).to_numpy()
    risk = np.where(contacted, samples["risk"] * 0.7, samples["risk"])
    outcomes = with_outcomes(samples["customers_now"], risk, seed=3)
    path = os.path.join(get_settings().data_path, "samples", "outcomes.csv")
    outcomes[["customer_id", "cancelled"]].to_csv(path, index=False)
    print(f"Wrote {path} (upload it to the sample list to see measured results)")


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--with-project", action="store_true")
    args = parser.parse_args()
    settings = get_settings()
    if settings.environment != "development":
        sys.exit("Refusing to seed: the demo password is public and this isn't development.")

    os.makedirs(settings.data_path, exist_ok=True)
    init_db()
    with SessionLocal() as db:
        user = seed_user(db)
        samples = write_samples(os.path.join(settings.data_path, "samples"))
        if args.with_project:
            seed_project(db, user, samples)


if __name__ == "__main__":
    main()
