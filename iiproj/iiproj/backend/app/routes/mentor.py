"""AI mentor chat. The rules and the compact prompt context live in services/mentor.py."""
from datetime import timedelta
from flask import Blueprint, current_app, g, jsonify
from ..agents.groq import generate_json, friendly_failure
from ..extensions import db
from ..middleware.auth import require_auth
from ..middleware.rate_limit import rate_limit
from ..services import mentor as rules
from ..services.store import now, project_for_user, serialize
from ..utils.validation import json_body, required_text
from .tracking import overview_for

bp = Blueprint("mentor", __name__)


def _history(project_id, owner_id):
    docs = db.collection("mentorChats").where("projectId", "==", project_id).where("ownerId", "==", owner_id).stream()
    return rules.sort_history([serialize(d) for d in docs])


def _context(project_id):
    """Fresh progress overview plus the small snapshot the chat header shows."""
    overview = overview_for(project_id)
    project = serialize(db.collection("projects").document(project_id).get())
    snap = rules.snapshot(project, overview)
    return project, overview, {**snap, "starterPrompts": rules.starter_prompts(snap)}


@bp.get("/projects/<project_id>/chat")
@require_auth("student")
def history(project_id):
    project_for_user(project_id, g.user, write=True)
    _, _, context = _context(project_id)
    return jsonify({"messages": _history(project_id, g.user["uid"]), "context": context})


@bp.post("/projects/<project_id>/chat")
@rate_limit(20, 60)
@require_auth("student")
def chat(project_id):
    project_for_user(project_id, g.user, write=True)
    data = json_body(["message"])
    question = required_text(data, "message", rules.MAX_QUESTION)
    project, overview, context = _context(project_id)
    past = _history(project_id, g.user["uid"])
    profile_snap = db.collection("studentProfiles").document(g.user["uid"]).get()
    profile = profile_snap.to_dict() if profile_snap.exists else {}

    if current_app.config.get("AI_MOCK_MODE"):
        raw = rules.mock_reply(question, overview)
    else:
        try:
            raw = generate_json(rules.MENTOR_PROMPT, rules.build_payload(question, project, profile, overview, past),
                                retries=1, max_output_tokens=rules.MENTOR_MAX_OUTPUT_TOKENS)
        except Exception as error:
            current_app.logger.warning("AI mentor failed: %s", error)
            return jsonify({"error": friendly_failure(error, "AI mentor")}), 503
    try:
        reply = rules.normalize_reply(raw)
    except rules.InvalidMentorReply:
        return jsonify({"error": "The AI mentor sent an answer in the wrong format. Please retry."}), 502

    # Save the pair only after a good answer, so a failed request can simply be retried.
    asked_at = now()
    answered_at = asked_at + timedelta(milliseconds=1)
    user_ref, ai_ref = db.collection("mentorChats").document(), db.collection("mentorChats").document()
    user_ref.set({"projectId": project_id, "ownerId": g.user["uid"], "role": "user", "content": question, "createdAt": asked_at})
    ai_ref.set({"projectId": project_id, "ownerId": g.user["uid"], "role": "assistant", "content": reply["answer"],
                "suggestedNextSteps": reply["suggestedNextSteps"], "week": context.get("week"), "createdAt": answered_at})
    return jsonify({
        "question": {"id": user_ref.id, "role": "user", "content": question, "createdAt": asked_at.isoformat()},
        "reply": {"id": ai_ref.id, "role": "assistant", "content": reply["answer"], "answer": reply["answer"],
                  "suggestedNextSteps": reply["suggestedNextSteps"], "createdAt": answered_at.isoformat()},
        "context": context,
    })


@bp.delete("/projects/<project_id>/chat")
@require_auth("student")
def clear(project_id):
    project_for_user(project_id, g.user, write=True)
    removed = 0
    for doc in db.collection("mentorChats").where("projectId", "==", project_id).where("ownerId", "==", g.user["uid"]).stream():
        db.collection("mentorChats").document(doc.id).delete()
        removed += 1
    return jsonify({"removed": removed})
