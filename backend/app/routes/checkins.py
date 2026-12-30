"""Weekly check-in conversation (Milestone 3, item 2).

Flow
----
1. POST   /projects/<id>/checkins                      start (or refuse if one is already open)
2. POST   /projects/<id>/checkins/<cid>/messages       one student turn -> one mentor turn
3. POST   /projects/<id>/checkins/<cid>/finish         summarise, save a progress update, refresh health
4. POST   /projects/<id>/checkins/<cid>/apply-suggestions   student confirms proposed milestone changes
   POST   /projects/<id>/checkins/<cid>/cancel         discard an open check-in
   GET    /projects/<id>/checkins                      history (summaries only) + current week
   GET    /projects/<id>/checkins/<cid>                full transcript (owner only)

All rules (what the mentor is told, validation, merging, readiness) live in services/checkin.py.
This module only does HTTP, authorisation, persistence and the AI call.
"""
import logging
from flask import Blueprint, current_app, g, jsonify, request
from ..agents.groq import friendly_failure, generate_json
from ..extensions import db
from ..middleware.auth import require_auth
from ..middleware.rate_limit import rate_limit
from ..services import checkin as rules
from ..services.health import refresh_project_health
from ..services.store import now, project_for_user, serialize
from ..services.tracking import recommendation
from .tracking import overview_for
from ..utils.errors import ApiError
from ..utils.validation import json_body, required_text

bp = Blueprint("checkins", __name__)
logger = logging.getLogger(__name__)
COLLECTION = "weeklyCheckIns"
MAX_MESSAGE_LEN = 2000
CONTEXT_MESSAGES = 12   # how much of the conversation is sent back to the model each turn


# --------------------------------------------------------------------------- helpers

def _ai(system_prompt, payload, mock, project_id):
    """One AI call. In AI_MOCK_MODE the deterministic stand-in from the service module is used instead."""
    if current_app.config.get("AI_MOCK_MODE"):
        return mock(payload)
    return generate_json(system_prompt, payload, usage_context={"projectId": project_id, "ownerId": g.user.get("uid"), "agent": "weekly_checkin"})


def _milestones(project_id):
    return [serialize(doc) for doc in db.collection("milestones").where("projectId", "==", project_id).stream()]


def _records(project_id):
    return [serialize(doc) for doc in db.collection(COLLECTION).where("projectId", "==", project_id).stream()]


def _load(project_id, check_in_id):
    """Loads a check-in that belongs to this project AND to the signed-in student, otherwise 404."""
    ref = db.collection(COLLECTION).document(check_in_id)
    snap = ref.get()
    record = snap.to_dict() if snap.exists else None
    if not record or record.get("projectId") != project_id or record.get("ownerId") != g.user["uid"]:
        raise ApiError("Check-in not found.", 404)
    return ref, record


def _view(record, include_messages=True):
    """What the API returns. Transcripts are private to the student, so history never includes them."""
    keys = ("id", "projectId", "week", "status", "coverage", "activeTopic", "collected", "studentTurns", "summary",
            "needsPlanReview", "progressUpdateId", "appliedSuggestions", "createdAt", "completedAt")
    view = {key: record.get(key) for key in keys}
    view["maxStudentTurns"] = rules.MAX_STUDENT_TURNS
    view["ready"] = rules.is_ready(record.get("coverage") or {}, record.get("studentTurns", 0))
    if include_messages:
        messages = record.get("messages", [])
        view["messages"] = messages
        last = next((m for m in reversed(messages) if m.get("role") == "assistant"), {})
        view["suggestedReplies"] = last.get("suggestedReplies", []) if record.get("status") == "active" else []
    return view


def _empty_collected():
    return {"completedTasks": [], "challenges": "", "hoursSpent": None, "confidence": None, "nextWeekPlan": [], "noProgress": False}


def _int_or_none(value):
    if isinstance(value, bool):
        return None
    try:
        return int(value)
    except (TypeError, ValueError):
        return None


# --------------------------------------------------------------------------- read

@bp.get("/projects/<project_id>/checkins")
@require_auth("student", "faculty", "admin")
def list_checkins(project_id):
    _, project = project_for_user(project_id, g.user)
    records = _records(project_id)
    done = sorted((r for r in records if r.get("status") == "completed"), key=lambda r: str(r.get("completedAt", "")), reverse=True)
    active = next((r for r in records if r.get("status") == "active" and r.get("ownerId") == g.user["uid"]), None)
    return jsonify({
        "currentWeek": rules.current_week(project),
        "activeCheckInId": active["id"] if active else None,
        "checkIns": [_view(r, include_messages=False) for r in done],
    })


@bp.get("/projects/<project_id>/checkins/<check_in_id>")
@require_auth("student")
def get_checkin(project_id, check_in_id):
    project_for_user(project_id, g.user, write=True)
    _, record = _load(project_id, check_in_id)
    return jsonify({"checkIn": _view({**record, "id": check_in_id})})


# --------------------------------------------------------------------------- start

@bp.post("/projects/<project_id>/checkins")
@rate_limit(20, 3600)
@require_auth("student")
def start(project_id):
    _, project = project_for_user(project_id, g.user, write=True)
    body = request.get_json(silent=True) or {}
    milestones = _milestones(project_id)
    if not milestones:
        raise ApiError("Generate your project blueprint before starting a weekly check-in.", 409)

    records = [r for r in _records(project_id) if r.get("ownerId") == g.user["uid"]]
    if any(r.get("status") == "active" for r in records):
        raise ApiError("You already have a check-in in progress. Continue or discard it first.", 409)

    week = rules.current_week(project)
    if body.get("week") not in (None, ""):
        week = _int_or_none(body["week"])
        if week is None or not 1 <= week <= 52:
            raise ApiError("Week must be a number from 1 to 52.")
    if any(r.get("status") == "completed" and r.get("week") == week for r in records) and body.get("force") is not True:
        raise ApiError(f"You have already completed a check-in for week {week}.", 409)

    previous = rules.previous_context([r for r in records])
    behind = rules.behind_milestones(milestones, week)
    payload = {"week": week, "projectTitle": project.get("title"), "milestones": rules.milestone_context(milestones),
               "behindScheduleMilestones": behind, "previousCheckIns": previous}
    fallback = rules.fallback_opening(week, milestones, previous)
    try:
        opening = rules.validate_turn(_ai(rules.OPENING_PROMPT, payload, lambda _p: {"reply": "[Mock mode] " + fallback}, project_id))
        reply, suggested = opening["reply"], opening["suggestedReplies"]
    except Exception as error:   # the AI being down must not stop a student from checking in
        logger.warning("Check-in opening fell back to the template (%s).", type(error).__name__)
        reply, suggested = fallback, []

    ref = db.collection(COLLECTION).document()
    ref.set({
        "projectId": project_id, "ownerId": g.user["uid"], "week": week, "status": "active",
        "messages": [{"role": "assistant", "content": reply, "suggestedReplies": suggested, "createdAt": now().isoformat()}],
        "collected": _empty_collected(), "coverage": {topic: False for topic in rules.TOPICS},
        "activeTopic": "progress", "studentTurns": 0, "createdAt": now(),
    })
    return jsonify({"checkIn": _view(serialize(ref.get()))}), 201


# --------------------------------------------------------------------------- one conversational turn

@bp.post("/projects/<project_id>/checkins/<check_in_id>/messages")
@rate_limit(30, 60)
@require_auth("student")
def send_message(project_id, check_in_id):
    _, project = project_for_user(project_id, g.user, write=True)
    ref, record = _load(project_id, check_in_id)
    if record.get("status") != "active":
        raise ApiError("This check-in is already finished.", 409)
    turns = record.get("studentTurns", 0)
    if turns >= rules.MAX_STUDENT_TURNS:
        raise ApiError("This check-in has reached its message limit. Please finish it to save your update.", 409)
    body = json_body(["message"])
    text = required_text(body, "message", MAX_MESSAGE_LEN)
    coverage_so_far = record.get("coverage", {})
    requested_topic = body.get("topic")
    if requested_topic is not None and requested_topic not in rules.TOPICS:
        raise ApiError("Choose a valid check-in topic.", 400)
    first_uncovered = next((item for item in rules.TOPICS if not coverage_so_far.get(item)), "progress")
    topic = requested_topic or record.get("activeTopic") or first_uncovered
    if coverage_so_far.get(topic):
        topic = first_uncovered

    # A bare "yes" does not tell us what task, blocker, time estimate, or next step to record.
    # Respond deterministically so the model cannot echo the same open question indefinitely.
    if rules.is_affirmative_only(text):
        stamp = now().isoformat()
        followup = rules.affirmation_followup(topic)
        messages = record.get("messages", []) + [
            {"role": "user", "content": text, "createdAt": stamp},
            {"role": "assistant", "content": followup, "suggestedReplies": [], "createdAt": stamp},
        ]
        ref.update({"messages": messages, "activeTopic": topic, "studentTurns": turns + 1})
        return jsonify({"checkIn": _view(serialize(ref.get()))})

    milestones = _milestones(project_id)
    history = [{"role": m["role"], "content": m["content"]} for m in record.get("messages", [])]
    payload = {
        "week": record["week"], "projectTitle": project.get("title"),
        "milestones": rules.milestone_context(milestones),
        "behindScheduleMilestones": rules.behind_milestones(milestones, record["week"]),
        "previousCheckIns": rules.previous_context([r for r in _records(project_id) if r.get("ownerId") == g.user["uid"]]),
        "coverageSoFar": coverage_so_far, "collectedSoFar": record.get("collected", {}), "focusTopic": topic,
        "conversation": (history + [{"role": "user", "content": text}])[-CONTEXT_MESSAGES:],
    }
    try:
        raw = _ai(rules.TURN_PROMPT, payload, rules.mock_turn, project_id)
    except Exception as error:
        return jsonify({"error": friendly_failure(error, "AI mentor")}), 503
    try:
        turn = rules.validate_turn(raw)
    except rules.InvalidAIResponse:
        return jsonify({"error": "The AI mentor returned an invalid response. Please retry."}), 502

    # Nothing is saved until the model's turn has been validated, so a failed turn can simply be retried.
    collected, coverage = rules.merge_collected(record.get("collected", {}), record.get("coverage", {}), turn["extracted"], turn["coverage"])
    next_topic = topic if not coverage.get(topic) else next((item for item in rules.TOPICS if not coverage.get(item)), topic)
    stamp = now().isoformat()
    messages = record.get("messages", []) + [
        {"role": "user", "content": text, "createdAt": stamp},
        {"role": "assistant", "content": turn["reply"], "suggestedReplies": turn["suggestedReplies"], "createdAt": stamp},
    ]
    ref.update({"messages": messages, "collected": collected, "coverage": coverage, "activeTopic": next_topic, "studentTurns": turns + 1})
    return jsonify({"checkIn": _view(serialize(ref.get()))})


# --------------------------------------------------------------------------- finish

@bp.post("/projects/<project_id>/checkins/<check_in_id>/finish")
@rate_limit(20, 3600)
@require_auth("student")
def finish(project_id, check_in_id):
    project_for_user(project_id, g.user, write=True)
    ref, record = _load(project_id, check_in_id)
    if record.get("status") != "active":
        raise ApiError("This check-in is already finished.", 409)
    body = request.get_json(silent=True) or {}
    coverage, turns = record.get("coverage", {}), record.get("studentTurns", 0)
    # The server, not the model, decides when a check-in may end. Finishing early is allowed only if
    # the student asks for it AND has at least reported their progress (an empty check-in is never saved).
    if not rules.is_ready(coverage, turns) and not (body.get("early") is True and coverage.get("progress")):
        raise ApiError("Your mentor still has a few questions. Answer them, or finish early once you have shared your progress.", 409)

    week, collected = record["week"], record.get("collected", {})
    milestones = _milestones(project_id)
    behind = rules.behind_milestones(milestones, week)
    payload = {"week": week, "collected": collected, "milestones": rules.milestone_context(milestones),
               "behindScheduleMilestones": behind,
               "transcript": [{"role": m["role"], "content": m["content"]} for m in record.get("messages", [])]}
    mock = bool(current_app.config.get("AI_MOCK_MODE"))
    try:
        summary = rules.normalize_summary(_ai(rules.SUMMARY_PROMPT, payload, rules.mock_summary, project_id), collected, milestones)
        if mock:
            summary["generatedBy"] = "mock"
    except Exception as error:   # fall back to a summary built only from what the student said
        logger.warning("Check-in summary fell back to the template (%s).", type(error).__name__)
        summary = rules.fallback_summary(collected, week)
    summary["needsPlanReview"] = rules.needs_plan_review(summary, collected, behind)

    stamp = now()
    progress_ref = db.collection("progressUpdates").document()
    progress_ref.set({
        "projectId": project_id, "ownerId": g.user["uid"], "summary": summary["summary"],
        "completedTasks": summary["completedTasks"], "challenges": rules.progress_challenges(summary),
        "week": week, "source": "checkin", "checkInId": ref.id, "createdAt": stamp,
    })
    health = refresh_project_health(project_id)
    ref.update({"status": "completed", "summary": summary, "needsPlanReview": summary["needsPlanReview"],
                "progressUpdateId": progress_ref.id, "appliedSuggestions": [], "completedAt": stamp})
    return jsonify({"checkIn": _view(serialize(ref.get())), "projectHealth": health, "planAdjustment": recommendation(overview_for(project_id))})


# --------------------------------------------------------------------------- student confirms suggested changes

@bp.post("/projects/<project_id>/checkins/<check_in_id>/apply-suggestions")
@require_auth("student")
def apply_suggestions(project_id, check_in_id):
    project_for_user(project_id, g.user, write=True)
    ref, record = _load(project_id, check_in_id)
    if record.get("status") != "completed":
        raise ApiError("Finish the check-in before applying its suggestions.", 409)
    body = json_body(["milestoneOrders"])
    orders = body["milestoneOrders"]
    if not isinstance(orders, list) or not orders or len(orders) > 6 or any(_int_or_none(o) is None for o in orders):
        raise ApiError("milestoneOrders must be a list of milestone numbers.")
    wanted = {_int_or_none(o) for o in orders}
    suggestions = {s["milestoneOrder"]: s for s in (record.get("summary") or {}).get("milestoneSuggestions", [])}
    already = set(record.get("appliedSuggestions") or [])
    applied, skipped = [], []
    for order in sorted(wanted):
        suggestion = suggestions.get(order)
        snap = next(iter(db.collection("milestones").where("projectId", "==", project_id).where("order", "==", order).limit(1).stream()), None)
        if suggestion is None or order in already or snap is None or snap.to_dict().get("status") == "Completed":
            skipped.append(order)
            continue
        progress = suggestion["suggestedProgress"]
        changes = {"progress": progress, "updatedAt": now()}
        if progress == 100:
            changes["status"] = "Completed"
        elif progress > 0:
            changes["status"] = "In Progress"
        db.collection("milestones").document(snap.id).update(changes)
        applied.append(order)
    ref.update({"appliedSuggestions": sorted(already | set(applied))})
    health = refresh_project_health(project_id)
    return jsonify({"applied": applied, "skipped": skipped, "checkIn": _view(serialize(ref.get())), "projectHealth": health})


# --------------------------------------------------------------------------- discard

@bp.post("/projects/<project_id>/checkins/<check_in_id>/cancel")
@require_auth("student")
def cancel(project_id, check_in_id):
    project_for_user(project_id, g.user, write=True)
    ref, record = _load(project_id, check_in_id)
    if record.get("status") != "active":
        raise ApiError("Only an open check-in can be discarded.", 409)
    ref.update({"status": "cancelled", "cancelledAt": now()})
    return jsonify({"status": "cancelled"})
