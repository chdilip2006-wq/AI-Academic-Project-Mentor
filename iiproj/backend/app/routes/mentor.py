from flask import Blueprint, current_app, g, jsonify
import re
from ..agents.groq import generate_json, friendly_failure
from ..extensions import db
from ..middleware.auth import require_auth
from ..middleware.rate_limit import rate_limit
from ..services.store import now, project_for_user, serialize
from ..utils.validation import json_body, required_text
from ..services.health import refresh_project_health
from ..services.storage import store_content
from ..services.document_formatting import professionalize_document, professionalize_progress_report

bp = Blueprint("mentor", __name__)

ACTION_TYPES = {"update_project", "update_milestone", "record_progress", "generate_document", "save_document", "create_project"}
DOCUMENT_TYPES = {"synopsis", "problem-statement", "objectives", "literature-review-outline", "methodology", "system-requirements", "progress-report", "final-report-outline"}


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


def _mentor_profile_context(profile, account_name=None):
    profile = profile or {}
    context = {key: _clip(profile.get(key), 500) for key in ("bio", "department", "year", "program", "interests", "previousProjectExperience") if profile.get(key) is not None}
    if isinstance(account_name, str) and account_name.strip():
        context["name"] = _clip(account_name.strip(), 120)
    skills = profile.get("skills")
    if isinstance(skills, list):
        context["skills"] = [{"name": _clip(item.get("name"), 80), "level": _clip(item.get("level"), 30)} for item in skills[:12] if isinstance(item, dict)]
    languages = profile.get("programmingLanguages")
    if isinstance(languages, list):
        context["programmingLanguages"] = _clip_items(languages, 12, 60)
    assessment = profile.get("skillAssessment")
    if isinstance(assessment, dict):
        domains = [{key: _clip(domain.get(key), 100) for key in ("domain", "correct", "total", "signal") if domain.get(key) is not None} for domain in assessment.get("domains", [])[:8] if isinstance(domain, dict)]
        context["skillAssessment"] = {"totalCorrect": _clip(assessment.get("totalCorrect")), "totalQuestions": _clip(assessment.get("totalQuestions")), "domains": domains}
        context["demonstratedStrengths"] = [item["domain"] for item in domains if item.get("signal") == "Demonstrated strength"]
        context["developingAreas"] = [item["domain"] for item in domains if item.get("signal") in ("Developing", "Build foundations")]
    return context


def _mentor_milestone_context(item):
    value = item.to_dict() or {}
    return {"week": _clip(value.get("week")), "order": _clip(value.get("order")), "title": _clip(value.get("title"), 140), "status": _clip(value.get("status"), 40), "progress": _clip(value.get("progress")), "tasks": _clip_items(value.get("tasks"), 3, 140), "deliverables": _clip_items(value.get("deliverables"), 3, 140), "completedTasks": _clip_items(value.get("completedTasks"), 4, 140), "description": _clip(value.get("description"), 450), "challenges": _clip(value.get("challenges"), 300)}


def _mentor_progress_context(item):
    value = item.to_dict() or {}
    return {"week": _clip(value.get("week")), "summary": _clip(value.get("summary"), 600), "completedTasks": _clip_items(value.get("completedTasks"), 4, 140), "challenges": _clip(value.get("challenges"), 300), "createdAt": _clip(str(value.get("createdAt", "")), 40)}


def _mentor_conversation_context(item):
    return {"role": _clip(item.get("role"), 20), "content": _clip(item.get("content"), 700), "suggestedNextSteps": _clip_items(item.get("suggestedNextSteps"), 3, 120)}


def _requested_document_save(message):
    text = message.lower()
    return bool(re.search(r"\b(save\w*|add\w*|store\w*|attach\w*|put)\b", text) and re.search(r"\b(document|documents|report)\b", text))


def _recent_report_source(messages):
    candidates = []
    for item in messages:
        content = item.get("content") if item.get("role") == "assistant" else None
        if not isinstance(content, str) or len(content.strip()) < 180:
            continue
        normalized = content.strip()
        first_part = normalized[:450].lower()
        score = min(len(normalized) // 900, 3)
        score += 4 if "report" in first_part else 0
        score += 2 if "completed tasks" in normalized.lower() else 0
        score += 2 if "deliverables" in normalized.lower() else 0
        score += 1 if re.search(r"(?m)^\s*(?:[-*]|\d+\.)\s+", normalized) else 0
        score -= 2 if "progress log" in first_part else 0
        candidates.append((score, normalized[-12000:]))
    return max(candidates, default=(0, ""), key=lambda candidate: candidate[0])[1]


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
            "You are a supportive academic project mentor and assistant. Answer the latest question. For simple unrelated questions, answer briefly and invite the student back to the project. Personalize using supplied profile details: if asked the student's name, use profile.name; discuss listed skills, demonstrated strengths, and developing areas tactfully and as assessment signals, not fixed judgments. Never say profile information is unavailable when it is present in the supplied context. If a profile detail is absent, say it is not listed rather than guessing. Use supplied current records as authoritative; never invent progress, results, schedule, technologies, or citations. Distinguish document saving from progress tracking: if the user asks to save/add/store a report or document in Saved Documents, use save_document; never use record_progress for that request. Use record_progress only when they ask to log project work/progress. If the student explicitly asks you to perform a change, prepare a structured action proposal instead of claiming it is done. Never propose a write action unless the user clearly requested it; ask a clarifying question in answer when details are missing. Allowed action types and exact payloads: update_project {title?,idea?}; update_milestone {milestoneOrder, status?,progress?,description?,completedTasks?,challenges?}; record_progress {summary,completedTasks?,challenges?,week?}; generate_document {type}; save_document {title,content,type}; create_project {title,idea,domain?}. For document type use one of synopsis, problem-statement, objectives, literature-review-outline, methodology, system-requirements, progress-report, final-report-outline. For save_document, save the requested report content to the document library. For update_milestone use an order from supplied milestones and status Not Started, In Progress, Completed, or Delayed. Return JSON with answer, suggestedNextSteps array, and action (null or {type,payload}). The action is only a proposal and will require student confirmation.",
            {"question": prompt, "profile": _mentor_profile_context(profile, g.user.get("name")), "project": _mentor_project_context(project), "milestones": [_mentor_milestone_context(item) for item in milestones[:8]], "progress": [_mentor_progress_context(item) for item in progress[-6:]], "conversation": [_mentor_conversation_context(item) for item in recent_context[-6:]]},
            retries=1,
            usage_context={"projectId": project_id, "ownerId": project.get("ownerId"), "agent": "mentor"},
        )
    except Exception as error:
        current_app.logger.exception("Project mentor AI call failed project_id=%s error_type=%s.", project_id, type(error).__name__)
        return jsonify({"error": friendly_failure(error, "AI mentor")}), 503
    if not isinstance(response, dict) or not isinstance(response.get("answer"), str) or not isinstance(response.get("suggestedNextSteps", []), list):
        return jsonify({"error": "The AI mentor returned an invalid response. Please retry."}), 502
    action = response.get("action")
    if _requested_document_save(prompt):
        report_content = _recent_report_source(recent_context)
        if report_content:
            report_title, report_content = professionalize_progress_report(report_content)
            action = {"type": "save_document", "payload": {"title": report_title, "content": report_content, "type": "progress-report"}}
            response["answer"] = "I found the report in our chat. Confirm below and I’ll save it to this project’s Saved Documents."
            response["suggestedNextSteps"] = []
    if action is not None and (not isinstance(action, dict) or action.get("type") not in ACTION_TYPES or not isinstance(action.get("payload"), dict)):
        action = None
    timestamp = now()
    user_ref, ai_ref = db.collection("mentorChats").document(), db.collection("mentorChats").document()
    user_ref.set({"projectId": project_id, "ownerId": g.user["uid"], "role": "user", "content": prompt, "createdAt": timestamp})
    saved = {"projectId": project_id, "ownerId": g.user["uid"], "role": "assistant", "content": response.get("answer", ""), "suggestedNextSteps": response.get("suggestedNextSteps", []), "createdAt": timestamp}
    if action:
        saved.update({"action": action, "actionStatus": "pending"})
    ai_ref.set(saved)
    return jsonify({"reply": {"id": ai_ref.id, "role": "assistant", **response, **({"actionStatus": "pending"} if action else {}), "createdAt": timestamp.isoformat()}})


def _action_error(message, status=400):
    return jsonify({"error": message}), status


@bp.post("/projects/<project_id>/chat/<message_id>/confirm")
@rate_limit(20, 60)
@require_auth("student")
def confirm_action(project_id, message_id):
    project_ref, project = project_for_user(project_id, g.user, write=True)
    ref = db.collection("mentorChats").document(message_id)
    snap = ref.get()
    proposal = snap.to_dict() if snap.exists else {}
    if proposal.get("projectId") != project_id or proposal.get("ownerId") != g.user["uid"] or proposal.get("role") != "assistant":
        return _action_error("Action proposal not found.", 404)
    if proposal.get("actionStatus") != "pending":
        return _action_error("This proposal has already been processed.", 409)
    action = proposal.get("action") or {}
    kind, payload = action.get("type"), action.get("payload") or {}
    if kind not in ACTION_TYPES or not isinstance(payload, dict):
        return _action_error("This action proposal is invalid.", 400)
    claimed = ref.collection.update_one({"_id": ref._doc_id, "actionStatus": "pending"}, {"$set": {"actionStatus": "processing"}})
    if not claimed.matched_count:
        return _action_error("This proposal has already been processed.", 409)

    result = {}
    if kind == "update_project":
        if project.get("status") == "completed": return _action_error("Completed projects cannot be edited.", 409)
        changes = {}
        for key, limit, minimum in (("title", 140, 1), ("idea", 3000, 10)):
            if key in payload:
                value = payload[key]
                if not isinstance(value, str) or not minimum <= len(value.strip()) <= limit: return _action_error(f"Proposed {key} is invalid.")
                changes[key] = value.strip()
        if not changes: return _action_error("The proposal contains no project changes.")
        changes["updatedAt"] = now(); project_ref.update(changes)
        result = {"message": "Project details updated.", "project": {**project, **changes, "id": project_id}}
    elif kind == "create_project":
        title, idea = payload.get("title"), payload.get("idea")
        if not isinstance(title, str) or not 1 <= len(title.strip()) <= 140 or not isinstance(idea, str) or not 10 <= len(idea.strip()) <= 3000: return _action_error("The proposed project title or description is invalid.")
        new_ref = db.collection("projects").document(); timestamp = now()
        created = {"ownerId": g.user["uid"], "studentId": g.user["uid"], "facultyId": None, "title": title.strip(), "idea": idea.strip(), "domain": str(payload.get("domain", ""))[:100], "status": "submitted", "planningStatus": "pending", "overallProgress": 0, "health": "On Track", "createdAt": timestamp, "updatedAt": timestamp}
        new_ref.set(created); result = {"message": "Project created. Open it to generate the blueprint.", "project": {**created, "id": new_ref.id}}
    elif kind == "update_milestone":
        try: order = int(payload.get("milestoneOrder"))
        except (ValueError, TypeError): return _action_error("The proposed milestone is invalid.")
        docs = list(db.collection("milestones").where("projectId", "==", project_id).stream())
        target = next((item for item in docs if int((item.to_dict() or {}).get("order", 0) or 0) == order), None)
        if not target: return _action_error("The proposed milestone was not found.", 404)
        changes = {}
        for key in ("description", "challenges"):
            if key in payload:
                value, limit = payload[key], 3000 if key == "description" else 1500
                if not isinstance(value, str) or len(value) > limit: return _action_error(f"Proposed {key} is invalid.")
                changes[key] = value
        if "completedTasks" in payload:
            tasks = payload["completedTasks"]
            if not isinstance(tasks, list) or len(tasks) > 30 or any(not isinstance(x, str) or len(x) > 300 for x in tasks): return _action_error("Proposed completed tasks are invalid.")
            changes["completedTasks"] = tasks
        if "status" in payload:
            if payload["status"] not in {"Not Started", "In Progress", "Completed", "Delayed"}: return _action_error("Proposed milestone status is invalid.")
            changes["status"] = payload["status"]
        if "progress" in payload:
            try: value = int(payload["progress"])
            except (ValueError, TypeError): return _action_error("Proposed milestone progress is invalid.")
            if not 0 <= value <= 100: return _action_error("Proposed milestone progress is invalid.")
            changes["progress"] = value
            if value == 100: changes["status"] = "Completed"
            elif value > 0 and "status" not in changes: changes["status"] = "In Progress"
        if not changes: return _action_error("The proposal contains no milestone changes.")
        changes["updatedAt"] = now(); db.collection("milestones").document(target.id).update(changes)
        result = {"message": f"Milestone {order} updated.", "projectHealth": refresh_project_health(project_id)}
    elif kind == "record_progress":
        summary, tasks, challenges, week = payload.get("summary"), payload.get("completedTasks", []), payload.get("challenges", ""), payload.get("week")
        if not isinstance(summary, str) or not summary.strip() or len(summary) > 3000: return _action_error("Proposed progress summary is invalid.")
        if not isinstance(tasks, list) or len(tasks) > 30 or any(not isinstance(x, str) or len(x) > 300 for x in tasks): return _action_error("Proposed completed tasks are invalid.")
        if not isinstance(challenges, str) or len(challenges) > 1500: return _action_error("Proposed challenges are invalid.")
        if week not in (None, ""):
            try: week = int(week)
            except (ValueError, TypeError): return _action_error("Proposed week is invalid.")
            if not 1 <= week <= 52: return _action_error("Proposed week is invalid.")
        progress_ref = db.collection("progressUpdates").document(); record = {"projectId": project_id, "ownerId": g.user["uid"], "summary": summary.strip(), "completedTasks": tasks, "challenges": challenges, "week": week, "createdAt": now()}
        progress_ref.set(record); result = {"message": "Progress report recorded.", "progressUpdate": {**record, "id": progress_ref.id}, "projectHealth": refresh_project_health(project_id)}
    elif kind == "save_document":
        title, content, doc_type = payload.get("title"), payload.get("content"), payload.get("type", "progress-report")
        if not isinstance(title, str) or not title.strip() or len(title.strip()) > 180: return _action_error("The proposed document title is invalid.")
        if not isinstance(content, str) or not content.strip() or len(content.encode("utf-8")) > 200000: return _action_error("The proposed document content is empty or too large.")
        if doc_type not in DOCUMENT_TYPES: return _action_error("The proposed document type is not supported.")
        title, content = professionalize_document(title, content, doc_type)
        try:
            stored = store_content("saved-mentor-report.md", content.encode("utf-8"), "text/markdown; charset=utf-8")
        except ValueError as error:
            return _action_error(str(error), 400)
        document_ref = db.collection("generatedDocuments").document()
        record = {"projectId": project_id, "ownerId": g.user["uid"], "type": doc_type, "title": title.strip(), **stored, "createdAt": now()}
        document_ref.set(record)
        result = {"message": "Report saved to Saved Documents.", "document": {"id": document_ref.id, "title": record["title"], "type": doc_type, "preview": content}}
    else:  # generate_document
        doc_type = payload.get("type")
        if doc_type not in DOCUMENT_TYPES: return _action_error("The requested document type is not supported.")
        updates = list(db.collection("progressUpdates").where("projectId", "==", project_id).stream()) if doc_type == "progress-report" else []
        try:
            generated = generate_json("You are an academic document writer. Return only the requested document itself in professional academic style, with a clear title, useful section headings, concise paragraphs and lists. Do not include greetings, chatty introductions, offers of help, or conversational sign-offs. Use only supplied facts; do not invent findings, data, citations or references. Mark missing facts as [To be completed by student]. Return JSON with title and Markdown content.", {"documentType": doc_type, "project": project, "progressUpdates": [u.to_dict() for u in updates]}, usage_context={"projectId": project_id, "ownerId": project.get("ownerId"), "agent": "document_generator"})
            content = generated.get("content") if isinstance(generated, dict) else None
            if not isinstance(content, str) or not content.strip(): return _action_error("The document generator returned an invalid result.", 502)
            title = str(generated.get("title", doc_type.replace("-", " ").title()))
            title, content = professionalize_document(title, content, doc_type)
            stored = store_content(f"{doc_type}-{int(now().timestamp())}.md", content.encode("utf-8"), "text/markdown; charset=utf-8")
            document_ref = db.collection("generatedDocuments").document(); record = {"projectId": project_id, "ownerId": g.user["uid"], "type": doc_type, "title": title, **stored, "createdAt": now()}
            document_ref.set(record); result = {"message": "Document generated and saved.", "document": {"id": document_ref.id, "title": record["title"], "type": doc_type, "preview": content}}
        except Exception as error:
            current_app.logger.exception("Mentor document action failed project_id=%s.", project_id)
            return jsonify({"error": friendly_failure(error, "document generator")}), 503
    ref.update({"actionStatus": "completed", "actionResult": result, "actionCompletedAt": now()})
    return jsonify(result)


@bp.post("/projects/<project_id>/chat/<message_id>/cancel")
@require_auth("student")
def cancel_action(project_id, message_id):
    project_for_user(project_id, g.user, write=True)
    ref = db.collection("mentorChats").document(message_id); snap = ref.get(); proposal = snap.to_dict() if snap.exists else {}
    if proposal.get("projectId") != project_id or proposal.get("ownerId") != g.user["uid"]: return _action_error("Action proposal not found.", 404)
    if proposal.get("actionStatus") != "pending": return _action_error("This proposal has already been processed.", 409)
    ref.update({"actionStatus": "cancelled", "actionCompletedAt": now()})
    return jsonify({"message": "Action cancelled."})
