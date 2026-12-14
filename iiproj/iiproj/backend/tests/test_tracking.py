"""Tests for progress tracking and plan adjustment (Milestone 3, item 3). No test calls Groq."""
import sys
from datetime import datetime, timedelta, timezone
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
sys.path.insert(0, str(Path(__file__).resolve().parent))

import jwt
import pytest
from app.services import tracking as t
from test_api import auth, client, register

PLAN = [
    {"id": "a", "order": 1, "week": 1, "title": "Design", "tasks": ["Wireframes", "Schema"], "deliverables": ["Spec"], "status": "Completed", "progress": 100},
    {"id": "b", "order": 2, "week": 2, "title": "Build", "tasks": ["API", "UI", "Auth"], "deliverables": ["Prototype"], "status": "In Progress", "progress": 30, "completedTasks": ["api"]},
    {"id": "c", "order": 3, "week": 4, "title": "Test", "tasks": ["Unit tests"], "deliverables": ["Report"], "status": "Not Started", "progress": 0},
]


# =========================================================================== rules

def test_milestone_state_is_deterministic():
    assert t.milestone_state(PLAN[0], 5) == "done"
    assert t.milestone_state(PLAN[1], 3) == "behind"        # planned week 2, now week 3, unfinished
    assert t.milestone_state(PLAN[1], 2) == "current"
    assert t.milestone_state(PLAN[2], 2) == "upcoming"
    assert t.milestone_state({"week": 5, "status": "Delayed"}, 1) == "behind"


def test_task_checklist_and_expected_pace():
    assert [x["done"] for x in t.task_items(PLAN[1])] == [True, False, False]      # "api" matches case-insensitively
    assert all(x["done"] for x in t.task_items(PLAN[0]))                            # completed milestone => all done
    assert t.expected_progress(PLAN, week=3) == round(100 * 2 / 3)                  # weeks 1 and 2 are due, week 4 is not
    assert t.expected_progress([], 3) == 0


def _overview(plan, week, updates=(), check_ins=(), suggestions=(), project=None):
    return t.build_overview(project or {"health": "On Track"}, [dict(m) for m in plan], list(updates), list(check_ins), list(suggestions), week)


def test_review_is_recommended_only_when_rules_say_so():
    calm = _overview(PLAN, week=2)
    assert calm["adjustmentRecommended"] is False and calm["signals"] == []
    behind = _overview(PLAN, week=4)
    codes = {s["code"] for s in behind["signals"]}
    assert behind["adjustmentRecommended"] and "behind_schedule" in codes
    assert [m["state"] for m in behind["milestones"]] == ["done", "behind", "current"]
    # a check-in that asked for a review is a signal on its own
    check_in = {"status": "completed", "week": 2, "completedAt": "2026-12-01T00:00:00+00:00", "summary": {"summary": "x"}, "needsPlanReview": True}
    assert "check_in" in {s["code"] for s in _overview(PLAN, week=2, check_ins=[check_in])["signals"]}
    # a reported blocker only matters when something is behind
    blocked = _overview(PLAN, 4, updates=[{"createdAt": "2026-12-02T00:00:00+00:00", "challenges": "API keeps failing"}])
    assert "blocked" in {s["code"] for s in blocked["signals"]}
    assert "blocked" not in {s["code"] for s in _overview(PLAN, 2, updates=[{"createdAt": "2026-12-02T00:00:00+00:00", "challenges": "API keeps failing"}])["signals"]}


def test_after_the_student_adjusts_the_plan_the_banner_stops_nagging():
    check_in = {"status": "completed", "week": 2, "completedAt": "2026-12-01T00:00:00+00:00", "summary": {"summary": "x"}, "needsPlanReview": True}
    accepted = {"id": "s1", "status": "accepted", "createdAt": "2026-12-03T00:00:00+00:00", "acceptedAt": "2026-12-03T00:00:00+00:00"}
    assert _overview(PLAN, 2, check_ins=[check_in], suggestions=[accepted])["adjustmentRecommended"] is False
    pending = {"id": "s2", "status": "pending", "createdAt": "2026-12-04T00:00:00+00:00", "suggestion": {"summary": "s", "proposedChanges": []}}
    old_pending = {"id": "s0", "status": "pending", "createdAt": "2026-11-01T00:00:00+00:00", "suggestion": {}}
    shown = _overview(PLAN, 2, suggestions=[accepted, pending, old_pending])["pendingSuggestion"]
    assert shown["id"] == "s2"                                                       # stale suggestions are not resurrected


def test_normalize_adjustment_keeps_only_changes_a_student_could_confirm():
    raw = {"summary": "Shift things.", "tradeoffs": "Later finish", "proposedChanges": [
        {"milestoneOrder": 2, "reason": "API took longer.", "suggestedTasks": ["UI", "Auth"], "suggestedWeek": 5},   # valid
        {"milestoneOrder": 2, "reason": "duplicate order", "suggestedWeek": 6},                                        # dup -> dropped
        {"milestoneOrder": 1, "reason": "completed work", "suggestedWeek": 6},                                         # completed -> dropped
        {"milestoneOrder": 9, "reason": "no such milestone", "suggestedWeek": 6},                                      # unknown
        {"milestoneOrder": 3, "reason": "", "suggestedWeek": 6},                                                       # no reason
        {"milestoneOrder": 3, "reason": "same tasks", "suggestedTasks": ["Unit tests"]},                               # nothing changes
        {"milestoneOrder": 3, "reason": "in the past", "suggestedWeek": 1},                                            # earlier than now
        "junk"]}
    result = t.normalize_adjustment(raw, PLAN, week=3)
    assert [c["milestoneOrder"] for c in result["proposedChanges"]] == [2]
    change = result["proposedChanges"][0]
    assert change["suggestedWeek"] == 5 and change["currentTasks"] == ["API", "UI", "Auth"] and result["tradeoffs"] == ["Later finish"]
    for bad in (None, {}, {"summary": "", "proposedChanges": []}, {"summary": "ok", "proposedChanges": "no"}):
        with pytest.raises(t.InvalidAdjustment):
            t.normalize_adjustment(bad, PLAN, 3)


def test_confirmed_changes_only_touch_allowed_fields_and_move_due_dates_with_the_week():
    milestone = {"week": 2, "dueDate": "2026-12-10", "tasks": ["a"], "status": "In Progress", "progress": 40}
    updates = t.adjustment_updates(milestone, {"suggestedTasks": ["b"], "revisedDeliverables": [], "suggestedWeek": 4, "progress": 100, "status": "Completed"})
    assert updates == {"tasks": ["b"], "week": 4, "dueDate": "2026-12-24"}           # progress/status in the change are ignored
    assert t.adjustment_updates(milestone, {"suggestedWeek": 99}) == {}


def test_mock_adjustment_is_useful_for_demos():
    payload = {"week": 4, "milestones": [dict(m, tasks=list(m["tasks"])) for m in PLAN]}
    result = t.mock_adjustment(payload)
    orders = {c["milestoneOrder"]: c for c in result["proposedChanges"]}
    assert orders[2]["suggestedWeek"] == 4 and orders[2]["suggestedTasks"] == ["UI", "Auth"] and orders[3]["suggestedWeek"] == 6
    assert t.normalize_adjustment(result, PLAN, 4)["proposedChanges"]                 # and it passes the validator


# =========================================================================== HTTP

def _behind_project(api, database, headers, weeks_ago=3):
    pid = api.post("/api/projects", headers=headers, json={"title": "Campus map", "idea": "A map that improves access around campus."}).json["project"]["id"]
    assert api.post(f"/api/projects/{pid}/plan", headers=headers).status_code == 200
    from bson import ObjectId
    database.projects.update_one({"_id": ObjectId(pid)}, {"$set": {"blueprint.generatedAt": datetime.now(timezone.utc) - timedelta(days=7 * weeks_ago)}})
    return pid


def test_progress_overview_suggestion_partial_apply_and_follow_up():
    api, database, _ = client({"AI_MOCK_MODE": True})
    headers = auth(register(api).json["token"])
    pid = _behind_project(api, database, headers)

    api.post(f"/api/projects/{pid}/progress", headers=headers, json={"summary": "Started", "challenges": "None"})   # any write refreshes health
    assert api.get(f"/api/projects/{pid}", headers=headers).json["project"]["health"] == "Needs Attention"   # behind the planned weeks
    overview = api.get(f"/api/projects/{pid}/progress-overview", headers=headers).json["overview"]
    assert overview["week"] == 4 and overview["adjustmentRecommended"] is True
    assert [m["state"] for m in overview["milestones"]] == ["behind", "behind", "behind", "current"]
    assert overview["pendingSuggestion"] is None

    suggestion = api.post(f"/api/projects/{pid}/plan-adjustments", headers=headers).json["suggestion"]
    assert len(suggestion["proposedChanges"]) >= 2 and all(c["currentWeek"] for c in suggestion["proposedChanges"])
    assert api.get(f"/api/projects/{pid}/progress-overview", headers=headers).json["overview"]["pendingSuggestion"]["id"] == suggestion["id"]

    assert api.post(f"/api/projects/{pid}/plan-adjustments/{suggestion['id']}/apply", headers=headers, json={}).status_code == 400   # needs confirm
    first = suggestion["proposedChanges"][0]["milestoneOrder"]
    before = {m["order"]: m["week"] for m in database.milestones.find({"projectId": pid})}
    applied = api.post(f"/api/projects/{pid}/plan-adjustments/{suggestion['id']}/apply", headers=headers, json={"confirm": True, "milestoneOrders": [first]})
    assert applied.status_code == 200 and applied.json["appliedMilestones"] == [first]
    after = {m["order"]: m["week"] for m in database.milestones.find({"projectId": pid})}
    assert after[first] == 4 and all(after[o] == before[o] for o in after if o != first)          # only the chosen milestone moved
    assert api.post(f"/api/projects/{pid}/plan-adjustments/{suggestion['id']}/apply", headers=headers, json={"confirm": True}).status_code == 409
    assert api.post(f"/api/projects/{pid}/plan-adjustments/{suggestion['id']}/apply", headers=headers, json={"confirm": True, "milestoneOrders": "x"}).status_code in (400, 409)


def test_saving_progress_and_check_ins_report_whether_a_review_is_recommended():
    api, database, _ = client({"AI_MOCK_MODE": True})
    headers = auth(register(api).json["token"])
    pid = _behind_project(api, database, headers)
    saved = api.post(f"/api/projects/{pid}/progress", headers=headers, json={"summary": "Did a little", "challenges": "None"}).json
    assert saved["planAdjustment"]["recommended"] is True and saved["planAdjustment"]["reasons"]
    cid = api.post(f"/api/projects/{pid}/checkins", headers=headers, json={}).json["checkIn"]["id"]
    for text in ("Set up repo", "Nothing blocking", "3 hours, 2/5", "Catch up"):
        api.post(f"/api/projects/{pid}/checkins/{cid}/messages", headers=headers, json={"message": text})
    done = api.post(f"/api/projects/{pid}/checkins/{cid}/finish", headers=headers, json={}).json
    assert done["planAdjustment"]["recommended"] is True and done["checkIn"]["needsPlanReview"] is True


def test_suggestions_need_a_blueprint_and_are_private():
    api, database, _ = client({"AI_MOCK_MODE": True})
    owner = auth(register(api).json["token"])
    other = auth(register(api, email="other@university.edu").json["token"])
    empty = api.post("/api/projects", headers=owner, json={"title": "Idea", "idea": "Only an idea, no plan generated yet."}).json["project"]["id"]
    assert api.post(f"/api/projects/{empty}/plan-adjustments", headers=owner).status_code == 409
    pid = _behind_project(api, database, owner)
    assert api.get(f"/api/projects/{pid}/progress-overview").status_code == 401
    assert api.get(f"/api/projects/{pid}/progress-overview", headers=other).status_code == 403
    assert api.post(f"/api/projects/{pid}/plan-adjustments", headers=other).status_code == 403
    suggestion = api.post(f"/api/projects/{pid}/plan-adjustments", headers=owner).json["suggestion"]
    assert api.post(f"/api/projects/{pid}/plan-adjustments/{suggestion['id']}/apply", headers=other, json={"confirm": True}).status_code == 403
    faculty_id = database.users.insert_one({"name": "Dr F", "email": "f@university.edu", "role": "faculty"}).inserted_id
    database.facultyAssignments.insert_one({"projectId": pid, "facultyId": str(faculty_id)})
    token = jwt.encode({"sub": str(faculty_id), "exp": datetime.now(timezone.utc) + timedelta(hours=1)}, "test-secret-key-long-enough-for-tests", algorithm="HS256")
    assert api.get(f"/api/projects/{pid}/progress-overview", headers=auth(token)).status_code == 200      # read-only access
    assert api.post(f"/api/projects/{pid}/plan-adjustments", headers=auth(token)).status_code == 403


def test_invalid_agent_output_is_rejected_and_ai_outage_is_friendly(monkeypatch):
    from app.routes import planning
    api, database, _ = client()
    from app.agents import groq
    monkeypatch.setattr(groq, "generate_agent_json", lambda agent, *_a, **_k: (groq.mock_agent_result(agent), {"model": "f", "status": "completed", "mode": "mock", "requestCount": 1, "latencyMs": 1, "inputTokens": 1, "outputTokens": 1, "totalTokens": 2, "estimatedCostUsd": None, "usageAvailable": True}))
    headers = auth(register(api).json["token"])
    pid = _behind_project(api, database, headers)
    monkeypatch.setattr(planning, "generate_json", lambda *_a, **_k: {"nonsense": True})
    assert api.post(f"/api/projects/{pid}/plan-adjustments", headers=headers).status_code == 502
    def down(*_a, **_k): raise RuntimeError("Groq could not produce a valid response. Please retry.")
    monkeypatch.setattr(planning, "generate_json", down)
    assert api.post(f"/api/projects/{pid}/plan-adjustments", headers=headers).status_code == 503
    assert database.planSuggestions.count_documents({}) == 0                          # nothing stored for failed calls
