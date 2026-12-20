"""Project service facade.

The behaviour lives in ``app.services.project``, one module per concern.
"""

from app.services.project.lifecycle import ProjectLifecycleMixin
from app.services.project.outcomes import OutcomeMixin
from app.services.project.retraining import RetrainingMixin
from app.services.project.scenarios import ScenarioMixin
from app.services.project.scoring import ScoringMixin
from app.services.project.training import TrainingMixin


class ProjectService(
    ProjectLifecycleMixin,
    TrainingMixin,
    RetrainingMixin,
    ScoringMixin,
    ScenarioMixin,
    OutcomeMixin,
):
    """Everything a route needs to work with one organisation's projects."""
