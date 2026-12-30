from flask import Blueprint, current_app, g, jsonify
from ..extensions import db
from ..middleware.auth import require_auth
from ..services.store import now, project_for_user, serialize
from ..utils.validation import json_body, required_text

bp = Blueprint("projects", __name__)


@bp.get("/projects")
@require_auth("student", "faculty", "admin")
def list_projects():
    if g.user["role"] == "student":
        docs = [doc for doc in db.collection("projects").stream() if (doc.to_dict() or {}).get("ownerId") == g.user["uid"] or g.user["uid"] in (doc.to_dict() or {}).get("memberIds", [])]
    elif g.user["role"] == "admin":
        docs = db.collection("projects").stream()
    else:
        assignments = list(db.collection("facultyAssignments").where("facultyId", "==", g.user["uid"]).stream())
        ids = {a.to_dict().get("projectId") for a in assignments}
        docs = [db.collection("projects").document(pid).get() for pid in ids if pid]
    return jsonify({"projects": [serialize(doc) for doc in docs if doc.exists]})


@bp.post("/projects")
@require_auth("student")
def create_project():
    data = json_body(["title", "idea"])
    title, idea = required_text(data, "title", 140), required_text(data, "idea", 3000, 10)
    ref = db.collection("projects").document()
    project = {"ownerId": g.user["uid"], "memberIds": [g.user["uid"]], "studentId": g.user["uid"], "facultyId": None, "title": title, "idea": idea, "domain": str(data.get("domain", ""))[:100], "status": "submitted", "planningStatus": "pending", "overallProgress": 0, "health": "On Track", "createdAt": now(), "updatedAt": now()}
    ref.set(project)
    current_app.logger.info("Project created project_id=%s; blueprint generation will start when the workspace opens.", ref.id)
    return jsonify({"project": {**project, "id": ref.id}}), 201


@bp.get("/projects/<project_id>")
@require_auth("student", "faculty", "admin")
def get_project(project_id):
    _, project = project_for_user(project_id, g.user)
    project["id"] = project_id
    return jsonify({"project": project})


def _team_roster(project):
    member_ids = list(dict.fromkeys([project.get("ownerId"), *project.get("memberIds", [])]))
    roster = []
    for uid in filter(None, member_ids):
        snapshot = db.collection("users").document(uid).get()
        if snapshot.exists:
            person = snapshot.to_dict() or {}
            roster.append({"uid": uid, "name": person.get("name", "Student"), "email": person.get("email", ""), "role": person.get("role", "student"), "isOwner": uid == project.get("ownerId")})
    return roster


@bp.get("/projects/<project_id>/members")
@require_auth("student", "faculty", "admin")
def list_project_members(project_id):
    _, project = project_for_user(project_id, g.user)
    assignments = db.collection("facultyAssignments").where("projectId", "==", project_id).stream()
    faculty_ids = {item.to_dict().get("facultyId") for item in assignments}
    faculty = []
    for uid in filter(None, faculty_ids):
        snapshot = db.collection("users").document(uid).get()
        if snapshot.exists:
            person = snapshot.to_dict() or {}
            faculty.append({"uid": uid, "name": person.get("name", "Faculty"), "email": person.get("email", ""), "role": "faculty"})
    can_manage = g.user.get("role") == "admin" or (g.user.get("role") == "student" and g.user["uid"] == project.get("ownerId"))
    return jsonify({"students": _team_roster(project), "faculty": faculty, "canManage": can_manage})


@bp.post("/projects/<project_id>/members")
@require_auth("student", "admin")
def add_project_member(project_id):
    ref, project = project_for_user(project_id, g.user, write=True)
    if g.user.get("role") != "admin" and g.user["uid"] != project.get("ownerId"):
        return jsonify({"error": "Only the project owner or an administrator can manage team membership."}), 403
    data = json_body(["email"])
    email = str(data["email"]).strip().lower()
    matches = list(db.collection("users").where("email", "==", email).limit(1).stream())
    if not matches or (matches[0].to_dict() or {}).get("role") != "student":
        return jsonify({"error": "Enter the email address of an existing student account."}), 404
    uid = matches[0].id
    member_ids = list(dict.fromkeys([project.get("ownerId"), *project.get("memberIds", [])]))
    if uid in member_ids:
        return jsonify({"message": "This student is already on the project team.", "students": _team_roster(project)}), 200
    if len(member_ids) >= 20:
        return jsonify({"error": "A project can have up to 20 student members."}), 409
    member_ids.append(uid)
    ref.update({"memberIds": member_ids, "updatedAt": now()})
    for assignment in db.collection("facultyAssignments").where("projectId", "==", project_id).stream():
        db.collection("facultyAssignments").document(assignment.id).update({"studentIds": member_ids, "updatedAt": now()})
    project["memberIds"] = member_ids
    return jsonify({"message": "Student added to the project team.", "students": _team_roster(project)}), 201


@bp.delete("/projects/<project_id>/members/<uid>")
@require_auth("student", "admin")
def remove_project_member(project_id, uid):
    ref, project = project_for_user(project_id, g.user, write=True)
    if g.user.get("role") != "admin" and g.user["uid"] != project.get("ownerId"):
        return jsonify({"error": "Only the project owner or an administrator can manage team membership."}), 403
    if uid == project.get("ownerId"):
        return jsonify({"error": "The project owner cannot be removed. Transfer project ownership before leaving the team."}), 409
    member_ids = list(dict.fromkeys([project.get("ownerId"), *project.get("memberIds", [])]))
    if uid not in member_ids:
        return jsonify({"error": "Student is not a member of this project."}), 404
    member_ids.remove(uid)
    ref.update({"memberIds": member_ids, "updatedAt": now()})
    for assignment in db.collection("facultyAssignments").where("projectId", "==", project_id).stream():
        db.collection("facultyAssignments").document(assignment.id).update({"studentIds": member_ids, "updatedAt": now()})
    return jsonify({"message": "Student removed from the project team."})


@bp.patch("/projects/<project_id>")
@require_auth("student")
def update_project(project_id):
    ref, project = project_for_user(project_id, g.user, write=True)
    if project.get("status") == "completed":
        return jsonify({"error": "Completed projects cannot be edited."}), 409
    data = json_body()
    changes = {}
    if "title" in data:
        changes["title"] = required_text(data, "title", 140)
    if "idea" in data:
        changes["idea"] = required_text(data, "idea", 3000, 10)
    if changes:
        changes["updatedAt"] = now()
        ref.update(changes)
    return jsonify({"project": {**project, **changes, "id": project_id}})
