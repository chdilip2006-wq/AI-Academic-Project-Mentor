from datetime import timedelta
from functools import wraps
from uuid import uuid4
from flask import Blueprint, current_app, g, jsonify, request
from pymongo.errors import DuplicateKeyError
from ..extensions import db
from ..middleware.auth import require_auth
from ..middleware.rate_limit import rate_limit
from ..services.store import now, project_for_user, serialize
from ..agents.groq import AGENT_NAMES, AgentRunError, latest_for_agent, generate_json, friendly_failure, planning_lock, run_planning
from ..services import tracking as tracking_rules
from ..services.checkin import current_week
from .tracking import overview_for

bp = Blueprint("planning", __name__)


def serialized_project_run(view):
    @wraps(view)
    def wrapped(project_id, *args, **kwargs):
        project_for_user(project_id, g.user, write=True)
        with planning_lock(project_id):
            lock_document = db.collection("planningLocks").document(project_id)
            raw = db.collection("planningLocks").collection
            ttl = int(current_app.config.get("AI_PLANNING_LOCK_TTL_SECONDS", 1200))
            raw.find_one_and_delete({"_id": lock_document._doc_id, "createdAt": {"$lt": now() - timedelta(seconds=ttl)}})
            request_lock_id = uuid4().hex
            try:
                raw.insert_one({"_id": lock_document._doc_id, "runId": request_lock_id, "createdAt": now()})
            except DuplicateKeyError:
                return jsonify({"error": "Blueprint generation is already running for this project."}), 409
            try:
                return view(project_id, *args, **kwargs)
            finally:
                raw.delete_one({"_id": lock_document._doc_id, "runId": request_lock_id})
    return wrapped


def _latest_records(project_id, run_id):
    records = [item.to_dict() or {} for item in db.collection("agentResults").where("projectId", "==", project_id).where("runId", "==", run_id).stream()]
    return {name: latest_for_agent(records, name) for name in AGENT_NAMES}


def _finish_plan(ref, project_id, project, results, blueprint):
    generated_at = now()
    blueprint["generatedAt"] = generated_at
    if project.get("blueprint"):
        prior_milestones = [serialize(item) for item in db.collection("milestones").where("projectId", "==", project_id).stream()]
        db.collection("blueprintHistory").document().set({"projectId": project_id, "ownerId": project["ownerId"], "blueprint": project["blueprint"], "milestones": prior_milestones, "archivedAt": generated_at})
        for old_milestone in db.collection("milestones").where("projectId", "==", project_id).stream():
            db.collection("milestones").document(old_milestone.id).delete()
    for index, milestone in enumerate(blueprint.get("planning", {}).get("milestones", [])):
        db.collection("milestones").document().set({**milestone, "projectId": project_id, "ownerId": project["ownerId"], "status": "Not Started", "progress": 0, "order": index + 1, "createdAt": generated_at, "updatedAt": generated_at})
    ref.update({"blueprint": blueprint, "planningStatus": "completed", "failedAgent": None, "planningError": None, "status": "planned", "updatedAt": generated_at})
    current_app.logger.info("Blueprint saved project_id=%s milestone_count=%s.", project_id, len(blueprint.get("planning", {}).get("milestones", [])))
    return jsonify({"blueprint": blueprint, "agentResults": results})


def _run_and_respond(ref, project_id, project, profile, run_id, start_index):
    ref.update({"planningStatus": "generating", "planningError": None, "updatedAt": now()})
    current_app.logger.info("Blueprint generation request accepted project_id=%s run_id=%s starting_at_agent=%s.", project_id, run_id, start_index + 1)
    try:
        results, blueprint = run_planning(project_id, run_id, project, profile, start_index)
        return _finish_plan(ref, project_id, project, results, blueprint)
    except AgentRunError as error:
        current_app.logger.warning("Blueprint generation paused project_id=%s failed_agent=%s reason=%s.", project_id, error.agent, error)
        ref.update({"planningStatus": "partial", "failedAgent": error.agent, "planningError": str(error)[:300], "updatedAt": now()})
        completed = [name for name, record in _latest_records(project_id, run_id).items() if record and record.get("status") == "completed"]
        return jsonify({"error": str(error), "failedAgent": error.agent, "completedAgents": completed, "retryEndpoint": f"/api/projects/{project_id}/plan/retry"}), 503
    except Exception as error:
        current_app.logger.exception("Blueprint processing failed project_id=%s.", project_id)
        ref.update({"planningStatus": "partial", "planningError": str(error)[:300], "updatedAt": now()})
        return jsonify({"error": "Blueprint processing failed after partial progress. Retry the incomplete agent from the project workspace."}), 503


@bp.post("/projects/<project_id>/plan")
@rate_limit(5, 600)
@require_auth("student")
@serialized_project_run
def generate_plan(project_id):
    ref, project = project_for_user(project_id, g.user, write=True)
    data = request.get_json(silent=True) or {}
    if project.get("planningStatus") == "generating":
        return jsonify({"error": "Blueprint generation is already running for this project."}), 409
    if project.get("planningStatus") == "partial" and project.get("planRunId") and not project.get("blueprint"):
        return jsonify({"error": "A partial run is saved. Resume it with the retry action to preserve completed agents."}), 409
    if project.get("blueprint") and data.get("confirmReplace") is not True:
        return jsonify({"error": "A blueprint already exists. Confirm replacement before generating a new plan."}), 409
    profile_doc = db.collection("studentProfiles").document(g.user["uid"]).get()
    profile = profile_doc.to_dict() if profile_doc.exists else {}
    run_id = uuid4().hex
    ref.update({"planRunId": run_id, "planningStatus": "generating", "failedAgent": None, "updatedAt": now()})
    return _run_and_respond(ref, project_id, project, profile, run_id, 0)


@bp.post("/projects/<project_id>/plan/retry")
@rate_limit(5, 600)
@require_auth("student")
@serialized_project_run
def retry_plan(project_id):
    ref, project = project_for_user(project_id, g.user, write=True)
    if project.get("planningStatus") == "generating":
        return jsonify({"error": "Blueprint generation is already running for this project."}), 409
    run_id = project.get("planRunId")
    if not run_id or project.get("planningStatus") != "partial":
        return jsonify({"error": "There is no incomplete blueprint run to resume."}), 409
    latest = _latest_records(project_id, run_id)
    start_index = next((index for index, name in enumerate(AGENT_NAMES) if not latest.get(name) or latest[name].get("status") != "completed"), len(AGENT_NAMES))
    profile_doc = db.collection("studentProfiles").document(g.user["uid"]).get()
    profile = profile_doc.to_dict() if profile_doc.exists else {}
    return _run_and_respond(ref, project_id, project, profile, run_id, start_index)


@bp.get("/projects/<project_id>/ai-usage")
@require_auth("student", "faculty", "admin")
def ai_usage(project_id):
    project_for_user(project_id, g.user)
    records = [item.to_dict() or {} for item in db.collection("agentResults").where("projectId", "==", project_id).stream()]
    records.extend(item.to_dict() or {} for item in db.collection("aiUsage").where("projectId", "==", project_id).stream())
    total = lambda key: sum(int(item.get(key, 0) or 0) for item in records)
    estimated = [float(item["estimatedCostUsd"]) for item in records if item.get("estimatedCostUsd") is not None]
    cost_coverage_complete = all(item.get("estimatedCostUsd") is not None for item in records if item.get("totalTokens") is not None)
    grouped = {}
    for record in records:
        name = record.get("agent")
        if name:
            grouped.setdefault(name, []).append(record)
    agent_names = list(AGENT_NAMES) + sorted(name for name in grouped if name not in AGENT_NAMES)
    agents = []
    for name in agent_names:
        rows = grouped.get(name, [])
        if not rows:
            agents.append({"agent": name, "model": None, "mode": None, "status": None, "latencyMs": None, "attempts": 0, "requests": 0, "inputTokens": 0, "outputTokens": 0, "totalTokens": 0, "estimatedCostUsd": None})
            continue
        latest = max(rows, key=lambda row: (int(row.get("sequence", 0) or 0), str(row.get("updatedAt") or row.get("createdAt") or "")))
        agent_estimates = [float(row["estimatedCostUsd"]) for row in rows if row.get("estimatedCostUsd") is not None]
        agents.append({
            "agent": name, "model": latest.get("model"), "mode": latest.get("mode"), "status": latest.get("status"),
            "latencyMs": latest.get("latencyMs"), "attempts": len(rows),
            "requests": sum(int(row.get("requestCount", 0) or 0) for row in rows),
            "inputTokens": sum(int(row.get("inputTokens", 0) or 0) for row in rows),
            "outputTokens": sum(int(row.get("outputTokens", 0) or 0) for row in rows),
            "totalTokens": sum(int(row.get("totalTokens", 0) or 0) for row in rows),
            "estimatedCostUsd": round(sum(agent_estimates), 8) if agent_estimates else None,
        })
    return jsonify({"usage": {
        "requests": total("requestCount"), "inputTokens": total("inputTokens"),
        "outputTokens": total("outputTokens"), "totalTokens": total("totalTokens"),
        "estimatedCostUsd": round(sum(estimated), 8) if estimated and cost_coverage_complete else None,
        "costEstimatesAvailable": bool(estimated) and cost_coverage_complete,
        "requestLimit": current_app.config.get("AI_MAX_AGENT_REQUESTS_PER_PROJECT", 25),
        "tokenLimit": current_app.config.get("AI_MAX_TOKENS_PER_PROJECT", 100000),
        "agents": agents,
    }})


@bp.get("/projects/<project_id>/plan-history")
@require_auth("student", "faculty", "admin")
def plan_history(project_id):
    project_for_user(project_id, g.user)
    docs = db.collection("blueprintHistory").where("projectId", "==", project_id).stream()
    history = [serialize(item) for item in docs]
    return jsonify({"history": sorted(history, key=lambda item: item.get("archivedAt", ""), reverse=True)})


@bp.post("/projects/<project_id>/plan-adjustments")
@rate_limit(10, 3600)
@require_auth("student")
def suggest_plan_adjustment(project_id):
    _, project = project_for_user(project_id, g.user, write=True)
    overview = overview_for(project_id)
    milestones = [serialize(item) for item in db.collection("milestones").where("projectId", "==", project_id).stream()]
    updates = [serialize(item) for item in db.collection("progressUpdates").where("projectId", "==", project_id).stream()]
    check_ins = [serialize(item) for item in db.collection("weeklyCheckIns").where("projectId", "==", project_id).stream()]
    try:
        suggestion = generate_json(tracking_rules.ADJUSTMENT_PROMPT, {"currentWeek": overview["week"], "milestones": milestones, "signals": overview["signals"], "progressUpdates": updates[-8:], "weeklyCheckIns": check_ins[-4:]}, usage_context={"projectId": project_id, "ownerId": project.get("ownerId"), "agent": "plan_adjustment"})
    except Exception as error:
        return jsonify({"error": friendly_failure(error, "plan adjustment service")}), 503
    try:
        suggestion = tracking_rules.normalize_adjustment(suggestion, milestones, overview["week"])
    except tracking_rules.InvalidAdjustment as error:
        return jsonify({"error": f"The plan adjustment could not be validated: {error}"}), 502
    ref = db.collection("planSuggestions").document()
    ref.set({"projectId": project_id, "ownerId": g.user["uid"], "suggestion": suggestion, "status": "pending", "createdAt": now()})
    return jsonify({"suggestion": {**suggestion, "id": ref.id}}), 201


@bp.post("/projects/<project_id>/plan-adjustments/<suggestion_id>/apply")
@require_auth("student")
def apply_plan_adjustment(project_id, suggestion_id):
    project_for_user(project_id, g.user, write=True)
    suggestion_ref = db.collection("planSuggestions").document(suggestion_id)
    snap = suggestion_ref.get()
    if not snap.exists or snap.to_dict().get("projectId") != project_id or snap.to_dict().get("ownerId") != g.user["uid"]:
        return jsonify({"error": "Plan suggestion not found."}), 404
    body = __import__("flask").request.get_json(silent=True) or {}
    if body.get("confirm") is not True:
        return jsonify({"error": "Confirm the changes before applying."}), 400
    suggestion_data = snap.to_dict().get("suggestion", {})
    applied = []
    requested = body.get("milestoneOrders")
    if requested is not None and (not isinstance(requested, list) or any(not isinstance(order, int) for order in requested)):
        return jsonify({"error": "Choose valid milestone numbers to update."}), 400
    selected = set(requested) if requested is not None else {change.get("milestoneOrder") for change in suggestion_data.get("proposedChanges", [])}
    for change in suggestion_data.get("proposedChanges", []):
        try:
            order = int(change.get("milestoneOrder"))
        except (ValueError, TypeError, AttributeError):
            continue
        milestone_docs = db.collection("milestones").where("projectId", "==", project_id).where("order", "==", order).limit(1).stream()
        milestone = next(iter(milestone_docs), None)
        if order not in selected or not milestone or milestone.to_dict().get("status") == "Completed":
            continue
        milestone_ref = db.collection("milestones").document(milestone.id)
        updates = tracking_rules.adjustment_updates(milestone.to_dict(), change)
        if not updates: continue
        milestone_ref.update({**updates, "updatedAt": now(), "lastPlanSuggestionId": suggestion_id})
        applied.append(order)
    suggestion_ref.update({"status": "accepted", "acceptedAt": now(), "appliedMilestones": applied})
    return jsonify({"message": "The confirmed plan changes were applied to remaining milestones.", "appliedMilestones": applied, "suggestion": suggestion_data})


@bp.post("/projects/<project_id>/plan-adjustments/<suggestion_id>/dismiss")
@require_auth("student")
def dismiss_plan_adjustment(project_id, suggestion_id):
    project_for_user(project_id, g.user, write=True)
    ref = db.collection("planSuggestions").document(suggestion_id)
    snap = ref.get()
    record = snap.to_dict() if snap.exists else {}
    if record.get("projectId") != project_id or record.get("ownerId") != g.user["uid"]:
        return jsonify({"error": "Plan suggestion not found."}), 404
    if record.get("status") == "pending": ref.update({"status": "dismissed", "dismissedAt": now()})
    return jsonify({"message": "Plan suggestion dismissed."})
