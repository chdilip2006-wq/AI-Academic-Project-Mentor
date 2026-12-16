"""Progress roadmap data (Milestone 3, item 3): one endpoint that tells the UI where the student stands
and whether a plan review is recommended. The rules live in services/tracking.py."""
from flask import Blueprint, g, jsonify
from ..extensions import db
from ..middleware.auth import require_auth
from ..services import checkin as checkin_rules
from ..services import tracking
from ..services.health import refresh_project_health
from ..services.store import project_for_user, serialize

bp = Blueprint("tracking", __name__)


def _rows(collection, project_id):
    return [serialize(doc) for doc in db.collection(collection).where("projectId", "==", project_id).stream()]


def overview_for(project_id, refresh_health=True):
    """Builds the overview from the *current* database state (so it is fresh right after a write).

    Health is recalculated first: weeks pass without any write, so a stored "On Track" label can be stale.
    """
    if refresh_health:
        refresh_project_health(project_id)
    snap = db.collection("projects").document(project_id).get()
    project = serialize(snap)
    week = checkin_rules.current_week(project)
    return tracking.build_overview(project, _rows("milestones", project_id), _rows("progressUpdates", project_id),
                                   _rows("weeklyCheckIns", project_id), _rows("planSuggestions", project_id), week)


@bp.get("/projects/<project_id>/progress-overview")
@require_auth("student", "faculty", "admin")
def progress_overview(project_id):
    project_for_user(project_id, g.user)
    return jsonify({"overview": overview_for(project_id)})
