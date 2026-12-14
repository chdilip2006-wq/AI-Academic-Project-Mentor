"""Tests for the weekly check-in conversation (Milestone 3, item 2).

Part 1 tests the pure rules in app/services/checkin.py (no Flask, no database).
Part 2 tests the HTTP flow with mongomock and either AI_MOCK_MODE or a scripted fake model.
No test ever calls Groq.
"""
import sys
from datetime import datetime, timedelta, timezone
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
sys.path.insert(0, str(Path(__file__).resolve().parent))

import pytest
from app.services import checkin as rules
from test_api import auth, client, register

NOW = datetime(2026, 12, 8, tzinfo=timezone.utc)


# =========================================================================== part 1: rules

def test_current_week_counts_from_blueprint_date_and_is_clamped():
    project = {"blueprint": {"generatedAt": (NOW - timedelta(days=15)).isoformat()}}
    assert rules.current_week(project, NOW) == 3            # days 14-20 are week 3
    assert rules.current_week({"createdAt": NOW.isoformat()}, NOW) == 1
    assert rules.current_week({}, NOW) == 1                 # no dates at all
    assert rules.current_week({"createdAt": (NOW - timedelta(days=3000)).isoformat()}, NOW) == 52
    assert rules.current_week({"createdAt": "not-a-date"}, NOW) == 1


def test_behind_milestones_is_a_deterministic_rule():
    plan = [{"order": 1, "week": 1, "status": "Completed"}, {"order": 2, "week": 2, "status": "In Progress"},
            {"order": 3, "week": 3, "status": "Not Started"}, {"order": 4, "week": 5, "status": "Not Started"}]
    assert rules.behind_milestones(plan, week=3) == [2]     # planned earlier than now and unfinished
    assert rules.behind_milestones(plan, week=1) == []


def test_merge_collected_validates_and_never_loses_coverage():
    collected, coverage = rules.merge_collected(
        {}, {}, {"completedTasks": ["Built login", "built LOGIN", "  ", 7], "hoursSpent": 6, "confidence": 4, "challenges": "None"},
        {"progress": True, "blockers": True, "effort": True})
    assert collected["completedTasks"] == ["Built login"]          # de-duplicated, non-strings dropped
    assert (collected["hoursSpent"], collected["confidence"]) == (6.0, 4)
    assert coverage == {"progress": True, "blockers": True, "effort": True, "nextSteps": False}
    # a later turn that "forgets" a topic cannot uncover it
    _, coverage = rules.merge_collected(collected, coverage, {}, {"progress": False})
    assert coverage["progress"] is True


def test_merge_collected_ignores_out_of_range_numbers_and_unbacked_coverage():
    collected, coverage = rules.merge_collected({}, {}, {"hoursSpent": 999, "confidence": 9, "nextWeekPlan": []},
                                                {"effort": True, "nextSteps": True})
    assert collected["hoursSpent"] is None and collected["confidence"] is None
    assert coverage["effort"] is False and coverage["nextSteps"] is False   # model claimed coverage with no data
    collected, _ = rules.merge_collected({}, {}, {"hoursSpent": True, "confidence": False}, {})
    assert collected["hoursSpent"] is None and collected["confidence"] is None   # booleans are not numbers


def test_progress_and_blockers_need_data_behind_them_but_doing_nothing_is_a_valid_answer():
    _, coverage = rules.merge_collected({}, {}, {}, {"progress": True, "blockers": True})
    assert coverage["progress"] is False and coverage["blockers"] is False
    collected, coverage = rules.merge_collected({}, {}, {"noProgress": True, "challenges": "Exams all week"}, {"progress": True, "blockers": True})
    assert coverage["progress"] is True and coverage["blockers"] is True and collected["noProgress"] is True


def test_validate_turn_rejects_unusable_output_and_trims_the_rest():
    for bad in (None, "text", {}, {"reply": ""}, {"reply": 5}):
        with pytest.raises(rules.InvalidAIResponse):
            rules.validate_turn(bad)
    turn = rules.validate_turn({"reply": " Hi ", "suggestedReplies": ["a", "b", "c", "d", 5], "extracted": "x", "coverage": []})
    assert turn["reply"] == "Hi" and turn["suggestedReplies"] == ["a", "b", "c"]
    assert turn["extracted"] == {} and turn["coverage"] == {}


def test_server_decides_when_a_check_in_is_ready():
    full = {t: True for t in rules.TOPICS}
    assert rules.is_ready(full, 1)
    assert not rules.is_ready({**full, "effort": False}, 3)
    assert rules.is_ready({}, rules.MAX_STUDENT_TURNS)            # hard cap


def test_normalize_summary_drops_invalid_or_pointless_suggestions():
    plan = [{"order": 1, "title": "Design", "progress": 40}, {"order": 2, "title": "Build", "progress": 0}]
    result = {"summary": "Good week.", "milestoneSuggestions": [
        {"milestoneOrder": 1, "suggestedProgress": 80, "reason": "Finished the schema."},   # valid
        {"milestoneOrder": 1, "suggestedProgress": 40, "reason": "No change."},             # same as current -> dropped
        {"milestoneOrder": 9, "suggestedProgress": 50, "reason": "No such milestone."},     # unknown -> dropped
        {"milestoneOrder": 2, "suggestedProgress": 150, "reason": "Out of range."},         # dropped
        {"milestoneOrder": 2, "suggestedProgress": 30, "reason": ""},                       # no reason -> dropped
        {"milestoneOrder": True, "suggestedProgress": 30, "reason": "bool"}, "junk"]}
    summary = rules.normalize_summary(result, {"completedTasks": ["x"], "challenges": "None", "nextWeekPlan": ["y"]}, plan)
    assert [s["milestoneOrder"] for s in summary["milestoneSuggestions"]] == [1]
    assert summary["completedTasks"] == ["x"] and summary["nextWeekFocus"] == ["y"]   # filled from collected
    with pytest.raises(rules.InvalidAIResponse):
        rules.normalize_summary({"summary": ""}, {}, plan)
    # "no blockers" in any wording is stored as the single canonical value "None"
    assert rules.normalize_summary({"summary": "ok", "challenges": "No blockers this week"}, {}, plan)["challenges"] == "None"
    assert rules.fallback_summary({"challenges": "Nothing really"}, 2)["challenges"] == "None"
    assert rules.fallback_summary({"challenges": "Wi-Fi is unreliable"}, 2)["challenges"] == "Wi-Fi is unreliable"


def test_plan_review_combines_model_opinion_with_deterministic_signals():
    assert rules.needs_plan_review({"needsPlanReview": True}, {}, [])
    assert rules.needs_plan_review({}, {"confidence": 2, "challenges": "None"}, [])
    assert rules.needs_plan_review({}, {"challenges": "API keeps failing"}, behind=[1])
    assert not rules.needs_plan_review({}, {"challenges": "API keeps failing", "confidence": 4}, behind=[])
    assert not rules.needs_plan_review({}, {"challenges": "None", "confidence": 4}, behind=[1])


def test_blockers_are_stored_in_the_format_project_health_understands():
    assert rules.progress_challenges({"challenges": "No blockers"}) == "None"
    assert rules.progress_challenges({"challenges": "No blockers this week."}) == "None"
    assert rules.progress_challenges({"challenges": "Nothing really"}) == "None"
    assert rules.progress_challenges({"challenges": "No internet at home"}) == "No internet at home"            # a real blocker
    assert rules.progress_challenges({"challenges": "No blockers, but the API is slow"}).startswith("No blockers, but")
    assert rules.progress_challenges({"challenges": ""}) == "None"
    assert rules.progress_challenges({"challenges": "Dataset access delayed"}) == "Dataset access delayed"


# =========================================================================== part 2: HTTP flow

def _planned_project(api, headers):
    project = api.post("/api/projects", headers=headers, json={"title": "Campus map", "idea": "A map that improves access around campus."}).json["project"]
    assert api.post(f"/api/projects/{project['id']}/plan", headers=headers).status_code == 200
    return project["id"]


def _base(pid): return f"/api/projects/{pid}/checkins"


def _full_mock_check_in(api, headers, pid):
    started = api.post(_base(pid), headers=headers, json={}).json["checkIn"]
    for text in ("Finished the requirements document", "No blockers this week", "6 hours, 4/5", "Start the prototype"):
        reply = api.post(f"{_base(pid)}/{started['id']}/messages", headers=headers, json={"message": text})
        assert reply.status_code == 200, reply.json
    return started["id"], reply.json["checkIn"]


def test_full_check_in_flow_in_mock_mode_saves_progress_and_updates_health():
    api, database, _ = client({"AI_MOCK_MODE": True})
    headers = auth(register(api).json["token"])
    pid = _planned_project(api, headers)

    started = api.post(_base(pid), headers=headers, json={}).json["checkIn"]
    assert started["status"] == "active" and started["week"] == 1 and started["messages"][0]["role"] == "assistant"
    assert api.get(_base(pid), headers=headers).json["activeCheckInId"] == started["id"]

    cid, state = started["id"], started
    for text in ("Finished the requirements document", "No blockers this week"):
        state = api.post(f"{_base(pid)}/{cid}/messages", headers=headers, json={"message": text}).json["checkIn"]
    assert state["ready"] is False and state["coverage"]["blockers"] is True
    early = api.post(f"{_base(pid)}/{cid}/finish", headers=headers, json={})
    assert early.status_code == 409                                   # server refuses: topics still open
    for text in ("6 hours, 4/5", "Start the prototype"):
        state = api.post(f"{_base(pid)}/{cid}/messages", headers=headers, json={"message": text}).json["checkIn"]
    assert state["ready"] is True and state["studentTurns"] == 4
    assert state["collected"]["hoursSpent"] == 6.0 and state["collected"]["confidence"] == 4

    done = api.post(f"{_base(pid)}/{cid}/finish", headers=headers, json={})
    assert done.status_code == 200, done.json
    assert done.json["checkIn"]["status"] == "completed" and done.json["checkIn"]["summary"]["generatedBy"] == "mock"
    saved = database.progressUpdates.find_one({"projectId": pid})
    assert saved["source"] == "checkin" and saved["week"] == 1 and saved["challenges"] == "None"
    assert done.json["projectHealth"]["health"] == "On Track"
    history = api.get(_base(pid), headers=headers).json
    assert history["activeCheckInId"] is None and len(history["checkIns"]) == 1 and "messages" not in history["checkIns"][0]
    # finishing twice, or talking after it finished, is rejected
    assert api.post(f"{_base(pid)}/{cid}/finish", headers=headers, json={}).status_code == 409
    assert api.post(f"{_base(pid)}/{cid}/messages", headers=headers, json={"message": "more"}).status_code == 409
    # only one check-in per week unless the student forces another
    assert api.post(_base(pid), headers=headers, json={}).status_code == 409
    assert api.post(_base(pid), headers=headers, json={"force": True}).status_code == 201


def test_a_reported_blocker_makes_project_health_needs_attention():
    api, _, _ = client({"AI_MOCK_MODE": True})
    headers = auth(register(api).json["token"])
    pid = _planned_project(api, headers)
    cid = api.post(_base(pid), headers=headers, json={}).json["checkIn"]["id"]
    for text in ("Set up the repo", "The map API key keeps being rejected", "5 hours, 3/5", "Fix the API key"):
        api.post(f"{_base(pid)}/{cid}/messages", headers=headers, json={"message": text})
    done = api.post(f"{_base(pid)}/{cid}/finish", headers=headers, json={}).json
    assert done["projectHealth"]["health"] == "Needs Attention"
    assert "map API key" in done["checkIn"]["collected"]["challenges"]


def test_start_requires_a_blueprint_and_only_one_open_check_in():
    api, _, _ = client({"AI_MOCK_MODE": True})
    headers = auth(register(api).json["token"])
    empty = api.post("/api/projects", headers=headers, json={"title": "Idea", "idea": "Only an idea, no plan generated yet."}).json["project"]["id"]
    assert api.post(_base(empty), headers=headers, json={}).status_code == 409
    pid = _planned_project(api, headers)
    assert api.post(_base(pid), headers=headers, json={"week": 99}).status_code == 400
    first = api.post(_base(pid), headers=headers, json={"week": 2})
    assert first.status_code == 201 and first.json["checkIn"]["week"] == 2
    assert api.post(_base(pid), headers=headers, json={"week": 3}).status_code == 409   # one already open
    assert api.post(f"{_base(pid)}/{first.json['checkIn']['id']}/cancel", headers=headers).status_code == 200
    assert api.post(_base(pid), headers=headers, json={"week": 3}).status_code == 201   # free again


def test_early_finish_needs_progress_and_the_message_cap_is_enforced():
    api, _, _ = client({"AI_MOCK_MODE": True})
    headers = auth(register(api).json["token"])
    pid = _planned_project(api, headers)
    cid = api.post(_base(pid), headers=headers, json={}).json["checkIn"]["id"]
    assert api.post(f"{_base(pid)}/{cid}/finish", headers=headers, json={"early": True}).status_code == 409   # nothing reported
    assert api.post(f"{_base(pid)}/{cid}/messages", headers=headers, json={"message": "   "}).status_code == 400
    assert api.post(f"{_base(pid)}/{cid}/messages", headers=headers, json={"message": "x" * 2001}).status_code == 400
    api.post(f"{_base(pid)}/{cid}/messages", headers=headers, json={"message": "Wrote the report outline"})
    assert api.post(f"{_base(pid)}/{cid}/finish", headers=headers, json={"early": True}).status_code == 200

    cid = api.post(_base(pid), headers=headers, json={"week": 5}).json["checkIn"]["id"]
    for _ in range(rules.MAX_STUDENT_TURNS):
        assert api.post(f"{_base(pid)}/{cid}/messages", headers=headers, json={"message": "ok"}).status_code == 200
    assert api.post(f"{_base(pid)}/{cid}/messages", headers=headers, json={"message": "ok"}).status_code == 409
    assert api.post(f"{_base(pid)}/{cid}/finish", headers=headers, json={}).status_code == 200   # cap makes it ready


def test_invalid_model_output_is_not_saved_and_ai_outages_fall_back(monkeypatch):
    from app.routes import checkins
    api, database, _ = client()          # real (non-mock) code path; the model is faked below
    headers = auth(register(api).json["token"])
    # plan the project with mock agents, then switch the check-in model to a scripted fake
    from app.agents import groq
    monkeypatch.setattr(groq, "generate_agent_json", lambda agent, *_a, **_k: (groq.mock_agent_result(agent), {"model": "fixture", "status": "completed", "mode": "mock", "requestCount": 1, "latencyMs": 1, "inputTokens": 1, "outputTokens": 1, "totalTokens": 2, "estimatedCostUsd": None, "usageAvailable": True}))
    pid = _planned_project(api, headers)

    def down(*_a, **_k): raise RuntimeError("Groq could not produce a valid response. Please retry.")
    monkeypatch.setattr(checkins, "generate_json", down)
    started = api.post(_base(pid), headers=headers, json={})
    assert started.status_code == 201                                  # opening falls back to the template
    cid = started.json["checkIn"]["id"]
    assert "week 1 check-in" in started.json["checkIn"]["messages"][0]["content"]
    assert api.post(f"{_base(pid)}/{cid}/messages", headers=headers, json={"message": "Did some work"}).status_code == 503

    monkeypatch.setattr(checkins, "generate_json", lambda *_a, **_k: {"oops": "no reply field"})
    assert api.post(f"{_base(pid)}/{cid}/messages", headers=headers, json={"message": "Did some work"}).status_code == 502
    stored = database.weeklyCheckIns.find_one({})
    assert stored["studentTurns"] == 0 and len(stored["messages"]) == 1   # failed turns leave no trace

    # a model that claims everything is covered without any data cannot end the check-in
    monkeypatch.setattr(checkins, "generate_json", lambda *_a, **_k: {"reply": "All done!", "extracted": {}, "coverage": {t: True for t in rules.TOPICS}, "wrapUp": True})
    state = api.post(f"{_base(pid)}/{cid}/messages", headers=headers, json={"message": "hello"}).json["checkIn"]
    assert state["ready"] is False
    assert api.post(f"{_base(pid)}/{cid}/finish", headers=headers, json={"early": True}).status_code == 409


def test_summary_failure_uses_deterministic_fallback_and_suggestions_need_confirmation(monkeypatch):
    from app.agents import groq
    from app.routes import checkins
    monkeypatch.setattr(groq, "generate_agent_json", lambda agent, *_a, **_k: (groq.mock_agent_result(agent), {"model": "f", "status": "completed", "mode": "mock", "requestCount": 1, "latencyMs": 1, "inputTokens": 1, "outputTokens": 1, "totalTokens": 2, "estimatedCostUsd": None, "usageAvailable": True}))
    api, database, _ = client()
    headers = auth(register(api).json["token"])
    pid = _planned_project(api, headers)
    turn = {"reply": "Thanks!", "extracted": {"completedTasks": ["Wrote requirements"], "challenges": "None", "hoursSpent": 5, "confidence": 4, "nextWeekPlan": ["Prototype"]}, "coverage": {t: True for t in rules.TOPICS}}
    scripted = {"opening": {"reply": "Hi, week 1. What did you finish?", "suggestedReplies": ["Wrote requirements"]}, "turn": turn}
    monkeypatch.setattr(checkins, "generate_json", lambda prompt, payload, **_k: scripted["opening"] if prompt == rules.OPENING_PROMPT else scripted["turn"] if prompt == rules.TURN_PROMPT else (_ for _ in ()).throw(RuntimeError("down")))
    started = api.post(_base(pid), headers=headers, json={}).json["checkIn"]
    assert started["suggestedReplies"] == ["Wrote requirements"]
    cid = started["id"]
    assert api.post(f"{_base(pid)}/{cid}/messages", headers=headers, json={"message": "Wrote requirements, 5h, 4/5, next prototype"}).json["checkIn"]["ready"] is True
    done = api.post(f"{_base(pid)}/{cid}/finish", headers=headers, json={}).json["checkIn"]
    assert done["summary"]["generatedBy"] == "fallback"                                # AI summary failed
    assert "Wrote requirements" in done["summary"]["summary"]

    # now a successful summary with a suggestion: nothing changes until the student confirms
    cid2 = api.post(_base(pid), headers=headers, json={"force": True}).json["checkIn"]["id"]
    api.post(f"{_base(pid)}/{cid2}/messages", headers=headers, json={"message": "all done"})
    summary = {"summary": "Great week.", "milestoneSuggestions": [{"milestoneOrder": 1, "suggestedProgress": 100, "reason": "Requirements finished."}]}
    monkeypatch.setattr(checkins, "generate_json", lambda prompt, payload, **_k: summary)
    done = api.post(f"{_base(pid)}/{cid2}/finish", headers=headers, json={}).json["checkIn"]
    assert done["summary"]["generatedBy"] == "ai" and len(done["summary"]["milestoneSuggestions"]) == 1
    first = database.milestones.find_one({"projectId": pid, "order": 1})
    assert first["status"] != "Completed"                                               # not applied yet
    assert api.post(f"{_base(pid)}/{cid2}/apply-suggestions", headers=headers, json={"milestoneOrders": []}).status_code == 400
    applied = api.post(f"{_base(pid)}/{cid2}/apply-suggestions", headers=headers, json={"milestoneOrders": [1, 3]})
    assert applied.json["applied"] == [1] and applied.json["skipped"] == [3]            # 3 was never suggested
    assert database.milestones.find_one({"_id": first["_id"]})["status"] == "Completed"
    again = api.post(f"{_base(pid)}/{cid2}/apply-suggestions", headers=headers, json={"milestoneOrders": [1]})
    assert again.json["applied"] == [] and again.json["skipped"] == [1]                 # not applied twice


def test_check_ins_are_private_to_their_student_and_faculty_only_read_summaries():
    api, database, _ = client({"AI_MOCK_MODE": True})
    owner = auth(register(api).json["token"])
    other = auth(register(api, email="other@university.edu").json["token"])
    pid = _planned_project(api, owner)
    cid, _ = _full_mock_check_in(api, owner, pid)
    api.post(f"{_base(pid)}/{cid}/finish", headers=owner, json={})

    assert api.get(_base(pid)).status_code == 401
    assert api.get(_base(pid), headers=other).status_code == 403
    assert api.post(_base(pid), headers=other, json={}).status_code == 403
    assert api.post(f"{_base(pid)}/{cid}/messages", headers=other, json={"message": "hi"}).status_code == 403
    assert api.get(f"{_base(pid)}/{cid}", headers=other).status_code == 403
    assert api.get(f"{_base(pid)}/{cid}", headers=owner).json["checkIn"]["messages"]

    # a student cannot reach a check-in through a different project of their own
    other_project = _planned_project(api, other)
    assert api.get(f"{_base(other_project)}/{cid}", headers=other).status_code == 404
    assert api.get(f"{_base(pid)}/not-an-id", headers=owner).status_code == 404

    # an assigned faculty member sees summaries but no transcripts and cannot write
    faculty_id = database.users.insert_one({"name": "Dr F", "email": "f@university.edu", "role": "faculty"}).inserted_id
    database.facultyAssignments.insert_one({"projectId": pid, "facultyId": str(faculty_id)})
    import jwt
    token = jwt.encode({"sub": str(faculty_id), "exp": datetime.now(timezone.utc) + timedelta(hours=1)}, "test-secret-key-long-enough-for-tests", algorithm="HS256")
    faculty = auth(token)
    listing = api.get(_base(pid), headers=faculty)
    assert listing.status_code == 200 and len(listing.json["checkIns"]) == 1 and listing.json["activeCheckInId"] is None
    assert "messages" not in listing.json["checkIns"][0]
    assert api.get(f"{_base(pid)}/{cid}", headers=faculty).status_code == 403
    assert api.post(_base(pid), headers=faculty, json={}).status_code == 403
