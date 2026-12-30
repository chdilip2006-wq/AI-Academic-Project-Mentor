from flask import Blueprint, g, jsonify
from ..extensions import db
from ..middleware.auth import require_auth
from ..services.store import now, serialize
from ..utils.validation import json_body, required_text

bp = Blueprint("messages", __name__)


def _mapped_contacts(uid, role):
    users = {doc.id: doc.to_dict() or {} for doc in db.collection("users").stream()}
    projects = {doc.id: doc.to_dict() or {} for doc in db.collection("projects").stream()}
    assignments = [doc.to_dict() or {} for doc in db.collection("facultyAssignments").stream()]
    mapped = {}

    def add(person_id, project_id=None):
        if not person_id or person_id == uid or person_id not in users:
            return
        entry = mapped.setdefault(person_id, set())
        if project_id:
            entry.add(project_id)

    if role == "admin":
        for person_id in users:
            add(person_id)
    else:
        for person_id, person in users.items():
            if person.get("role") == "admin":
                add(person_id)
        if role == "student":
            for project_id, project in projects.items():
                members = set(project.get("memberIds", [])) | {project.get("ownerId")}
                if uid not in members:
                    continue
                for person_id in members:
                    if users.get(person_id, {}).get("role") == "student":
                        add(person_id, project_id)
                for assignment in assignments:
                    if assignment.get("projectId") == project_id:
                        add(assignment.get("facultyId"), project_id)
        elif role == "faculty":
            for assignment in assignments:
                if assignment.get("facultyId") != uid:
                    continue
                project_id = assignment.get("projectId")
                project = projects.get(project_id, {})
                members = set(project.get("memberIds", [])) | {project.get("ownerId")}
                for person_id in members:
                    if users.get(person_id, {}).get("role") == "student":
                        add(person_id, project_id)

    contacts = []
    for person_id, project_ids in mapped.items():
        person = users[person_id]
        related_projects = [{"id": project_id, "title": projects.get(project_id, {}).get("title", "Project")} for project_id in sorted(project_ids)]
        contacts.append({"uid": person_id, "name": person.get("name", "User"), "email": person.get("email", ""), "role": person.get("role", "student"), "projects": related_projects})
    contacts.sort(key=lambda person: (person["role"], person["name"].lower()))
    return contacts


def _conversation_allowed(conversation, uid):
    participants = conversation.get("participantIds", [])
    if uid not in participants:
        return False
    other_id = next((person_id for person_id in participants if person_id != uid), None)
    if not other_id:
        return False
    me = db.collection("users").document(uid).get()
    other = db.collection("users").document(other_id).get()
    if not me.exists or not other.exists:
        return False
    related = {contact["uid"]: contact for contact in _mapped_contacts(uid, (me.to_dict() or {}).get("role"))}
    if other_id not in related:
        return False
    project_id = conversation.get("projectId")
    return not project_id or any(item["id"] == project_id for item in related[other_id].get("projects", []))


@bp.get("/messages/contacts")
@require_auth("student", "faculty", "admin")
def list_contacts():
    return jsonify({"contacts": _mapped_contacts(g.user["uid"], g.user["role"])})


@bp.get("/messages")
@require_auth("student", "faculty", "admin")
def list_conversations():
    uid = g.user["uid"]
    contacts = {item["uid"]: item for item in _mapped_contacts(uid, g.user["role"])}
    rows = []
    for doc in db.collection("messageConversations").stream():
        conversation = serialize(doc)
        if not _conversation_allowed(conversation, uid):
            continue
        other_id = next(person_id for person_id in conversation["participantIds"] if person_id != uid)
        person = contacts[other_id]
        rows.append({**conversation, "contact": person})
    rows.sort(key=lambda item: item.get("updatedAt", ""), reverse=True)
    return jsonify({"conversations": rows[:100]})


def _find_or_create_conversation(uid, recipient_id, project_id):
    participant_ids = sorted([uid, recipient_id])
    for doc in db.collection("messageConversations").stream():
        item = doc.to_dict() or {}
        if sorted(item.get("participantIds", [])) == participant_ids and item.get("projectId") == project_id:
            return doc.id, item
    ref = db.collection("messageConversations").document()
    timestamp = now()
    item = {"participantIds": participant_ids, "projectId": project_id, "lastMessage": "", "lastMessageAt": timestamp, "createdAt": timestamp, "updatedAt": timestamp}
    ref.set(item)
    return ref.id, item


@bp.post("/messages")
@require_auth("student", "faculty", "admin")
def start_conversation():
    data = json_body(["recipientId", "text"])
    recipient_id = str(data["recipientId"])
    contact = next((item for item in _mapped_contacts(g.user["uid"], g.user["role"]) if item["uid"] == recipient_id), None)
    if not contact:
        return jsonify({"error": "You can message only users connected through the project or account hierarchy."}), 403
    project_id = data.get("projectId")
    related_project_ids = [item["id"] for item in contact.get("projects", [])]
    if project_id and project_id not in related_project_ids:
        return jsonify({"error": "That project is not shared by you and this user."}), 403
    if not project_id and related_project_ids:
        project_id = related_project_ids[0]
    text = required_text(data, "text", 4000)
    conversation_id, _ = _find_or_create_conversation(g.user["uid"], recipient_id, project_id)
    timestamp = now()
    message_ref = db.collection("messages").document()
    message_ref.set({"conversationId": conversation_id, "senderId": g.user["uid"], "recipientId": recipient_id, "text": text, "createdAt": timestamp})
    db.collection("messageConversations").document(conversation_id).update({"lastMessage": text[:180], "lastMessageAt": timestamp, "updatedAt": timestamp})
    conversation = db.collection("messageConversations").document(conversation_id).get()
    return jsonify({"conversation": {**serialize(conversation), "contact": contact}, "message": serialize(message_ref.get())}), 201


@bp.get("/messages/<conversation_id>")
@require_auth("student", "faculty", "admin")
def read_conversation(conversation_id):
    snapshot = db.collection("messageConversations").document(conversation_id).get()
    if not snapshot.exists:
        return jsonify({"error": "Conversation not found."}), 404
    conversation = serialize(snapshot)
    if not _conversation_allowed(conversation, g.user["uid"]):
        return jsonify({"error": "This conversation is outside your project or account access."}), 403
    messages = [serialize(doc) for doc in db.collection("messages").where("conversationId", "==", conversation_id).stream()]
    messages.sort(key=lambda item: item.get("createdAt", ""))
    return jsonify({"conversation": conversation, "messages": messages[-200:]})


@bp.post("/messages/<conversation_id>")
@require_auth("student", "faculty", "admin")
def reply_conversation(conversation_id):
    snapshot = db.collection("messageConversations").document(conversation_id).get()
    if not snapshot.exists:
        return jsonify({"error": "Conversation not found."}), 404
    conversation = serialize(snapshot)
    if not _conversation_allowed(conversation, g.user["uid"]):
        return jsonify({"error": "This conversation is outside your project or account access."}), 403
    data = json_body(["text"])
    text = required_text(data, "text", 4000)
    recipient_id = next(person_id for person_id in conversation["participantIds"] if person_id != g.user["uid"])
    timestamp = now()
    ref = db.collection("messages").document()
    ref.set({"conversationId": conversation_id, "senderId": g.user["uid"], "recipientId": recipient_id, "text": text, "createdAt": timestamp})
    db.collection("messageConversations").document(conversation_id).update({"lastMessage": text[:180], "lastMessageAt": timestamp, "updatedAt": timestamp})
    return jsonify({"message": serialize(ref.get())}), 201
