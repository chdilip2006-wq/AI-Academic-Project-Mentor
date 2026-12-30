from flask import Blueprint, g, jsonify
from hashlib import sha256
import json
from ..extensions import db
from ..middleware.auth import require_auth
from ..middleware.rate_limit import rate_limit
from ..services.store import now, project_for_user, serialize

bp = Blueprint("faculty", __name__)


def _faculty_summary(project_id, project, milestones, progress, force=False):
    from ..agents.groq import generate_json
    risk_docs = [serialize(item) for item in db.collection("riskAssessments").where("projectId", "==", project_id).stream()]
    project_context = {key: project.get(key) for key in ("title", "idea", "domain", "status", "planningStatus", "overallProgress", "health", "blueprint", "memberIds")}
    input_data = {"project": project_context, "milestones": milestones, "progress": progress, "risks": risk_docs}
    fingerprint = sha256(json.dumps(input_data, sort_keys=True, default=str, ensure_ascii=False).encode("utf-8")).hexdigest()
    existing = project.get("facultySummary")
    if existing and project.get("facultySummaryInputHash") == fingerprint and not force:
        generated_at = project.get("facultySummaryGeneratedAt")
        generated_at = generated_at.isoformat() if hasattr(generated_at, "isoformat") else generated_at
        return {"summary": existing, "generatedAt": generated_at, "stale": False}
    try:
        result = generate_json(
            "Write a concise, professional faculty mentor summary in 3-5 sentences. State current project health, verified progress, blockers and one useful next focus when the supplied data supports them. Use only supplied facts. Do not invent completed work, risks, blockers, dates, or results. Return JSON with key summary.",
            input_data,
            usage_context={"projectId": project_id, "ownerId": project.get("ownerId"), "agent": "faculty_summary"},
        )
        summary = result.get("summary") if isinstance(result, dict) else None
        if not isinstance(summary, str) or not summary.strip():
            raise ValueError("The faculty summary agent returned an empty summary.")
        saved_at = now()
        db.collection("projects").document(project_id).update({"facultySummary": summary.strip(), "facultySummaryGeneratedAt": saved_at, "facultySummaryInputHash": fingerprint})
        return {"summary": summary.strip(), "generatedAt": saved_at, "stale": False}
    except Exception as error:
        from flask import current_app
        current_app.logger.warning("Faculty summary refresh failed project_id=%s error_type=%s", project_id, type(error).__name__)
        generated_at = project.get("facultySummaryGeneratedAt")
        generated_at = generated_at.isoformat() if hasattr(generated_at, "isoformat") else generated_at
        return {"summary": existing or "The project summary will appear when the AI service is available.", "generatedAt": generated_at, "stale": bool(existing)}


@bp.get("/faculty/dashboard")
@require_auth("faculty", "admin")
def dashboard():
    if g.user["role"] == "admin":
        assignments = list(db.collection("facultyAssignments").stream())
        projects = list(db.collection("projects").stream())
    else:
        assignments = list(db.collection("facultyAssignments").where("facultyId", "==", g.user["uid"]).stream())
        projects = [db.collection("projects").document(a.to_dict().get("projectId", "")).get() for a in assignments]
    rows = []
    for doc in projects:
        if not doc.exists:
            continue
        project = serialize(doc)
        member_ids = list(dict.fromkeys([project.get("ownerId"), *project.get("memberIds", [])]))
        students = []
        for uid in filter(None, member_ids):
            user_doc = db.collection("users").document(uid).get()
            if user_doc.exists:
                user = user_doc.to_dict() or {}
                students.append({"uid": uid, "name": user.get("name", "Student"), "email": user.get("email", ""), "isOwner": uid == project.get("ownerId")})
        project["students"] = students
        project["student"] = students[0] if students else {"name": "Student"}
        rows.append(project)
    delayed = []
    for project in rows:
        project_milestones = db.collection("milestones").where("projectId", "==", project["id"]).stream()
        if any((milestone.to_dict() or {}).get("status") == "Delayed" for milestone in project_milestones):
            delayed.append(project)
    at_risk = [p for p in rows if p.get("health") == "At Risk" or p.get("planningStatus") == "failed"]
    in_progress = [p for p in rows if p.get("status", "").lower() in ("planned", "in progress")]
    completed = [p for p in rows if p.get("status", "").lower() == "completed"]
    return jsonify({"summary": {"assignedProjects": len(rows), "assignedStudents": len({student["uid"] for p in rows for student in p.get("students", [])}), "inProgress": len(in_progress), "completed": len(completed), "delayed": len(delayed), "atRisk": len(at_risk)}, "projects": rows})


@bp.get("/faculty/projects/<project_id>")
@require_auth("faculty", "admin")
def faculty_project(project_id):
    _, project = project_for_user(project_id, g.user)
    project["id"] = project_id
    member_ids = list(dict.fromkeys([project.get("ownerId"), *project.get("memberIds", [])]))
    project["students"] = []
    for uid in filter(None, member_ids):
        user_doc = db.collection("users").document(uid).get()
        if user_doc.exists:
            student = user_doc.to_dict() or {}
            project["students"].append({"uid": uid, "name": student.get("name", "Student"), "email": student.get("email", ""), "isOwner": uid == project.get("ownerId")})
    milestones = [serialize(d) for d in db.collection("milestones").where("projectId", "==", project_id).stream()]
    progress = [serialize(d) for d in db.collection("progressUpdates").where("projectId", "==", project_id).stream()]
    summary = _faculty_summary(project_id, project, milestones, progress)
    return jsonify({"project": project, "milestones": milestones, "progressUpdates": progress, "aiSummary": summary["summary"], "summaryGeneratedAt": summary["generatedAt"], "summaryStale": summary["stale"]})


@bp.post("/faculty/projects/<project_id>/summary")
@rate_limit(6, 3600)
@require_auth("faculty", "admin")
def generate_faculty_summary(project_id):
    _, project = project_for_user(project_id, g.user)
    milestones = [serialize(item) for item in db.collection("milestones").where("projectId", "==", project_id).stream()]
    progress = [serialize(item) for item in db.collection("progressUpdates").where("projectId", "==", project_id).stream()]
    summary = _faculty_summary(project_id, project, milestones, progress, force=True)
    if summary["stale"] or summary["summary"].startswith("The project summary will appear"):
        return jsonify({"error": "The faculty summary service is temporarily unavailable."}), 503
    generated_at = summary["generatedAt"]
    return jsonify({"aiSummary": summary["summary"], "summaryGeneratedAt": generated_at.isoformat() if hasattr(generated_at, "isoformat") else generated_at})
