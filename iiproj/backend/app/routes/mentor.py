from flask import Blueprint, current_app, g, jsonify
from ..agents.groq import generate_json, friendly_failure
from ..extensions import db
from ..middleware.auth import require_auth
from ..middleware.rate_limit import rate_limit
from ..services.store import now, project_for_user, serialize
from ..utils.validation import json_body, required_text

bp = Blueprint("mentor", __name__)


def _clip(value, limit=180):
    if isinstance(value, str):
        return value[:limit]
    if isinstance(value, (int, float, bool)) or value is None:
        return value
    return None


def _clip_items(values, count=4, limit=180):
    if not isinstance(values, list):
        return []
    return [text for text in (_clip(value, limit) for value in values[:count]) if text is not None]


def _mentor_project_context(project):
    context = {key: _clip(project.get(key), 3000 if key == "idea" else 160) for key in ("title", "idea", "domain", "status", "overallProgress") if project.get(key) is not None}
    blueprint = project.get("blueprint")
    if not isinstance(blueprint, dict):
        return context
    summary = {key: _clip(blueprint.get(key), 700) for key in ("title", "problemStatement") if blueprint.get(key) is not None}
    for key in ("objectives", "coreFeatures", "functionalRequirements", "nonFunctionalRequirements", "boundaries", "expectedOutcomes"):
        if blueprint.get(key):
            summary[key] = _clip_items(blueprint[key], count=4, limit=160)
    feasibility = blueprint.get("feasibility")
    if isinstance(feasibility, dict):
        summary["feasibility"] = {key: _clip(feasibility.get(key), 500) for key in ("technicalFeasibility", "complexity", "timeEstimateWeeks", "expectedDifficulty") if feasibility.get(key) is not None}
        for key in ("challenges", "assumptions", "requiredResources"):
            if feasibility.get(key):
                summary["feasibility"][key] = _clip_items(feasibility[key], count=3, limit=150)
    technology = blueprint.get("technology")
    if isinstance(technology, dict):
        summary["technology"] = {}
        for category in ("frontend", "backend", "database", "aiMl", "developmentTools", "recommendations"):
            entries = technology.get(category)
            if isinstance(entries, list) and entries:
                summary["technology"][category] = [{"name": _clip(item.get("name"), 100), "reasoning": _clip(item.get("reasoning"), 160)} for item in entries[:3] if isinstance(item, dict)]
    planning = blueprint.get("planning")
    if isinstance(planning, dict):
        summary["planning"] = {"estimatedWeeks": _clip(planning.get("estimatedWeeks"))}
        summary["planning"]["milestones"] = [{"week": _clip(item.get("week")), "title": _clip(item.get("title"), 140), "tasks": _clip_items(item.get("tasks"), 3, 140), "deliverables": _clip_items(item.get("deliverables"), 3, 140)} for item in planning.get("milestones", [])[:6] if isinstance(item, dict)]
    risks = blueprint.get("risks")
    if isinstance(risks, dict) and isinstance(risks.get("risks"), list):
        summary["risks"] = [{key: _clip(item.get(key), 180) for key in ("category", "description", "severity", "mitigation") if item.get(key) is not None} for item in risks["risks"][:4] if isinstance(item, dict)]
    context["blueprint"] = summary
    return context


def _mentor_profile_context(profile):
    profile = profile or {}
    context = {key: _clip(profile.get(key), 350) for key in ("department", "year", "program", "interests", "previousProjectExperience") if profile.get(key) is not None}
    skills = profile.get("skills")
    if isinstance(skills, list):
        context["skills"] = [{"name": _clip(item.get("name"), 80), "level": _clip(item.get("level"), 30)} for item in skills[:12] if isinstance(item, dict)]
    languages = profile.get("programmingLanguages")
    if isinstance(languages, list):
        context["programmingLanguages"] = _clip_items(languages, 12, 60)
    assessment = profile.get("skillAssessment")
    if isinstance(assessment, dict):
        context["skillAssessment"] = {"domains": [{key: _clip(domain.get(key), 100) for key in ("domain", "correct", "total", "signal") if domain.get(key) is not None} for domain in assessment.get("domains", [])[:8] if isinstance(domain, dict)]}
    return context


def _mentor_milestone_context(item):
    value = item.to_dict() or {}
    return {"week": _clip(value.get("week")), "order": _clip(value.get("order")), "title": _clip(value.get("title"), 140), "status": _clip(value.get("status"), 40), "progress": _clip(value.get("progress")), "tasks": _clip_items(value.get("tasks"), 3, 140), "deliverables": _clip_items(value.get("deliverables"), 3, 140), "completedTasks": _clip_items(value.get("completedTasks"), 4, 140), "description": _clip(value.get("description"), 450), "challenges": _clip(value.get("challenges"), 300)}


def _mentor_progress_context(item):
    value = item.to_dict() or {}
    return {"week": _clip(value.get("week")), "summary": _clip(value.get("summary"), 600), "completedTasks": _clip_items(value.get("completedTasks"), 4, 140), "challenges": _clip(value.get("challenges"), 300), "createdAt": _clip(str(value.get("createdAt", "")), 40)}


def _mentor_conversation_context(item):
    return {"role": _clip(item.get("role"), 20), "content": _clip(item.get("content"), 700), "suggestedNextSteps": _clip_items(item.get("suggestedNextSteps"), 3, 120)}


@bp.get("/projects/<project_id>/chat")
@require_auth("student")
def history(project_id):
    project_for_user(project_id, g.user, write=True)
    docs = db.collection("mentorChats").where("projectId", "==", project_id).where("ownerId", "==", g.user["uid"]).stream()
    return jsonify({"messages": sorted([serialize(d) for d in docs], key=lambda x: str(x.get("createdAt", "")))})


@bp.post("/projects/<project_id>/chat")
@rate_limit(20, 60)
@require_auth("student")
def chat(project_id):
    _, project = project_for_user(project_id, g.user, write=True)
    data = json_body(["message"])
    prompt = required_text(data, "message", 4000)
    recent = list(db.collection("mentorChats").where("projectId", "==", project_id).where("ownerId", "==", g.user["uid"]).stream())
    profile_snap = db.collection("studentProfiles").document(g.user["uid"]).get()
    progress = list(db.collection("progressUpdates").where("projectId", "==", project_id).stream())
    milestones = list(db.collection("milestones").where("projectId", "==", project_id).stream())
    try:
        recent_context = [item.to_dict() or {} for item in recent]
        recent_context.sort(key=lambda item: str(item.get("createdAt", "")))
        progress.sort(key=lambda item: str((item.to_dict() or {}).get("createdAt", "")))
        milestones.sort(key=lambda item: int((item.to_dict() or {}).get("order", 0) or 0))
        profile = profile_snap.to_dict() if profile_snap.exists else {}
        response = generate_json(
            "You are a supportive academic project mentor. Answer the student's latest question. The question may be unrelated to their project: for a simple general question, answer it briefly and then gently invite them to return to their project; do not refuse or treat an unrelated question as an error. For project questions, use the supplied project, profile, blueprint, milestones, and submitted progress. Treat those current records as authoritative; chat history may contain mistaken AI claims and must never override the records. For progress questions, report only work explicitly present in submitted progress or completed milestones. If no progress is recorded, say so plainly; never invent a project stack, repository, CI, completed work, percentage, schedule, or next steps. Keep answers concise and actionable. Do not claim project results or references. Return JSON with keys answer and suggestedNextSteps (array).",
            {"question": prompt, "profile": _mentor_profile_context(profile), "project": _mentor_project_context(project), "milestones": [_mentor_milestone_context(item) for item in milestones[:8]], "progress": [_mentor_progress_context(item) for item in progress[-6:]], "conversation": [_mentor_conversation_context(item) for item in recent_context[-6:]]},
            retries=1,
            usage_context={"projectId": project_id, "ownerId": project.get("ownerId"), "agent": "mentor"},
        )
    except Exception as error:
        current_app.logger.exception("Project mentor AI call failed project_id=%s error_type=%s.", project_id, type(error).__name__)
        return jsonify({"error": friendly_failure(error, "AI mentor")}), 503
    if not isinstance(response, dict) or not isinstance(response.get("answer"), str) or not isinstance(response.get("suggestedNextSteps", []), list):
        return jsonify({"error": "The AI mentor returned an invalid response. Please retry."}), 502
    timestamp = now()
    user_ref, ai_ref = db.collection("mentorChats").document(), db.collection("mentorChats").document()
    user_ref.set({"projectId": project_id, "ownerId": g.user["uid"], "role": "user", "content": prompt, "createdAt": timestamp})
    ai_ref.set({"projectId": project_id, "ownerId": g.user["uid"], "role": "assistant", "content": response.get("answer", ""), "suggestedNextSteps": response.get("suggestedNextSteps", []), "createdAt": timestamp})
    return jsonify({"reply": {"id": ai_ref.id, "role": "assistant", **response, "createdAt": timestamp.isoformat()}})
