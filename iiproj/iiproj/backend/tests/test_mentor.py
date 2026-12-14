"""Tests for the AI mentor chat and the progress-tracking fixes. No test calls Groq."""
import json
import sys
from io import BytesIO
from pathlib import Path
from urllib.error import HTTPError
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
sys.path.insert(0, str(Path(__file__).resolve().parent))

import pytest
from flask import Flask
from app.services import mentor as m
from test_api import auth, client, register
from test_tracking import _behind_project

OVERVIEW = {
    "week": 3, "plannedWeeks": 5, "overallProgress": 40, "expectedProgress": 62, "health": "Needs Attention",
    "adjustmentRecommended": True, "signals": [{"code": "behind_schedule", "message": "1 milestone is past the planned week."}],
    "milestones": [
        {"id": "a", "order": 1, "week": 1, "title": "Design", "state": "done", "progress": 100, "tasks": [{"text": "ER diagram", "done": True}]},
        {"id": "b", "order": 2, "week": 2, "title": "Backend API", "state": "behind", "progress": 33,
         "tasks": [{"text": "Set up Flask", "done": True}, {"text": "Event CRUD API", "done": False}, {"text": "JWT auth", "done": False}]},
        {"id": "c", "order": 3, "week": 3, "title": "Frontend", "state": "current", "progress": 0, "tasks": [{"text": "List page", "done": False}]},
    ],
    "lastCheckIn": None, "recentUpdates": [{"week": 2, "summary": "x" * 900, "challenges": "API errors"}],
}


# =========================================================================== rules

def test_focus_is_the_first_behind_milestone_and_starters_follow_it():
    snap = m.snapshot({}, OVERVIEW)
    assert snap["focus"]["title"] == "Backend API" and snap["focus"]["openTasks"] == ["Event CRUD API", "JWT auth"]
    assert snap["behindCount"] == 1 and snap["milestonesDone"] == 1 and snap["reviewRecommended"] is True
    prompts = m.starter_prompts(snap)
    assert "Backend API" in prompts[0] and "Event CRUD API" in prompts[1] and len(prompts) <= 4
    assert m.starter_prompts(m.snapshot({}, {"milestones": []}))[0] == m.STARTER_PROMPTS["none"]


def test_payload_is_compact_and_has_no_ids_or_raw_documents():
    project = {"id": "p1", "ownerId": "secret-owner", "title": "Smart Campus", "idea": "i" * 5000,
               "blueprint": {"problemStatement": "p", "coreFeatures": ["Events"] * 20, "technology": {"frontend": [{"name": "React", "reasoning": "r" * 500}]},
                             "planning": {"milestones": [{"title": "huge"}] * 50}, "risks": {"risks": [{"description": "r"}] * 30}}}
    history = [{"role": "user" if i % 2 == 0 else "assistant", "content": "c" * 2000} for i in range(30)]
    payload = m.build_payload("What now?", project, {"skills": [{"name": "Python"}], "rollNumber": "S-1"}, OVERVIEW, history)
    text = json.dumps(payload)
    assert "secret-owner" not in text and "rollNumber" not in text and "risks" not in payload["project"]
    assert len(payload["conversation"]) == m.HISTORY_TURNS and all(len(t["text"]) <= m.HISTORY_CHARS for t in payload["conversation"])
    assert payload["project"]["technology"] == {"frontend": ["React"]} and len(payload["project"]["idea"]) == 600
    assert payload["status"]["focus"]["title"] == "Backend API" and len(payload["recentUpdates"][0]["summary"]) == 200
    assert len(text) < 12000          # roughly 3k tokens even for a large project and a long chat


def test_reply_normalisation_accepts_small_shape_differences():
    assert m.normalize_reply({"answer": " Hi ", "suggestedNextSteps": "Do X"}) == {"answer": "Hi", "suggestedNextSteps": ["Do X"]}
    assert m.normalize_reply({"response": "Ok", "nextSteps": [{"step": "A"}, "A", "", 3, "B"]})["suggestedNextSteps"] == ["A", "B"]
    with pytest.raises(m.InvalidMentorReply):
        m.normalize_reply({"suggestedNextSteps": []})
    with pytest.raises(m.InvalidMentorReply):
        m.normalize_reply(["not", "a", "dict"])


def test_mock_reply_uses_the_real_plan():
    reply = m.mock_reply("help", OVERVIEW)
    assert "Backend API" in reply["answer"] and "Event CRUD API" in reply["answer"]
    assert any("plan adjustment" in s for s in reply["suggestedNextSteps"])


def test_history_sorts_question_before_answer_on_timestamp_ties():
    rows = [{"role": "assistant", "createdAt": "2026-12-01T10:00:00+00:00"}, {"role": "user", "createdAt": "2026-12-01T10:00:00+00:00"},
            {"role": "user", "createdAt": "2026-11-30T10:00:00+00:00"}]
    assert [r["role"] for r in m.sort_history(rows)] == ["user", "user", "assistant"]


# =========================================================================== Groq error handling

def _groq_app():
    app = Flask(__name__)
    app.config.update(GROQ_API_KEY="k", GROQ_MODEL="openai/gpt-oss-20b", AI_DEFAULT_MAX_OUTPUT_TOKENS=4096)
    return app


def _http_error(code, body, headers=None):
    return HTTPError("https://api.groq.com", code, "err", headers or {}, BytesIO(json.dumps(body).encode()))


def test_too_large_and_rate_limit_errors_are_explained_not_hidden(monkeypatch):
    from app.agents import groq
    calls = []

    def too_large(*_a, **_k):
        calls.append(1)
        raise groq.GroqRequestError(413, "Request too large for model `openai/gpt-oss-20b` ... tokens per minute (TPM): Limit 8000, Requested 9500")
    monkeypatch.setattr(groq, "_groq_completion", too_large)
    with _groq_app().app_context(), pytest.raises(RuntimeError) as info:
        groq.generate_json("p", {}, retries=2)
    assert "too large" in str(info.value) and len(calls) == 1                 # 413 is not retried
    assert groq.friendly_failure(info.value, "AI mentor") == str(info.value)  # and reaches the student as is

    monkeypatch.setattr(groq.time, "sleep", lambda *_: None)
    def limited(*_a, **_k): raise groq.GroqRequestError(429, "Rate limit reached", retry_after=7)
    monkeypatch.setattr(groq, "_groq_completion", limited)
    with _groq_app().app_context(), pytest.raises(RuntimeError, match="rate limit .*8 seconds"):
        groq.generate_json("p", {}, retries=1)


def test_json_mode_failure_falls_back_to_lenient_parsing(monkeypatch):
    from app.agents import groq
    modes = []

    def fake(_key, _model, _messages, _timeout, _tokens, json_mode=True):
        modes.append(json_mode)
        if json_mode:
            raise groq.GroqRequestError(400, "Failed to generate JSON (json_validate_failed)")
        return {"choices": [{"message": {"content": "Sure!\n```json\n{\"answer\": \"ok\"}\n```"}}]}
    monkeypatch.setattr(groq, "_groq_completion", fake)
    with _groq_app().app_context():
        assert groq.generate_json("p", {}, retries=1) == {"answer": "ok"}
    assert modes == [True, False]


def test_reasoning_that_uses_every_token_is_retried_with_more_room(monkeypatch):
    from app.agents import groq
    budgets = []

    def fake(_key, _model, _messages, _timeout, tokens, json_mode=True):
        budgets.append(tokens)
        if len(budgets) == 1:
            return {"choices": [{"message": {"content": ""}, "finish_reason": "length"}]}
        return {"choices": [{"message": {"content": "{\"answer\": \"done\"}"}}]}
    monkeypatch.setattr(groq, "_groq_completion", fake)
    monkeypatch.setattr(groq.time, "sleep", lambda *_: None)
    with _groq_app().app_context():
        assert groq.generate_json("p", {}, retries=1, max_output_tokens=1000) == {"answer": "done"}
    assert budgets == [1000, 2000]


def test_http_error_body_and_retry_after_are_read(monkeypatch):
    from app.agents import groq
    def opener(*_a, **_k):
        raise _http_error(429, {"error": {"message": "Slow down", "code": "rate_limit_exceeded"}}, {"retry-after": "3"})
    monkeypatch.setattr(groq, "urlopen", opener)
    with _groq_app().app_context(), pytest.raises(groq.GroqRequestError) as info:
        groq._groq_completion("k", "openai/gpt-oss-20b", [], 1000, 100)
    assert info.value.code == 429 and info.value.retry_after == 3 and "rate_limit_exceeded" in info.value.message


# =========================================================================== HTTP: mentor

def test_mentor_chat_round_trip_with_context_and_clear(monkeypatch):
    api, database, _ = client({"AI_MOCK_MODE": True})
    headers = auth(register(api).json["token"])
    pid = _behind_project(api, database, headers)
    first = api.get(f"/api/projects/{pid}/chat", headers=headers).json
    assert first["messages"] == [] and first["context"]["hasPlan"] and first["context"]["focus"]["state"] == "behind"
    assert first["context"]["starterPrompts"]

    sent = api.post(f"/api/projects/{pid}/chat", headers=headers, json={"message": "What should I do first?"}).json
    assert sent["question"]["content"] == "What should I do first?" and "[Mock mode]" in sent["reply"]["content"]
    history = api.get(f"/api/projects/{pid}/chat", headers=headers).json["messages"]
    assert [x["role"] for x in history] == ["user", "assistant"] and history[1]["suggestedNextSteps"]

    assert api.delete(f"/api/projects/{pid}/chat", headers=headers).json["removed"] == 2
    assert api.get(f"/api/projects/{pid}/chat", headers=headers).json["messages"] == []


def test_mentor_failure_shows_the_reason_and_saves_nothing(monkeypatch):
    from app.routes import mentor
    api, database, _ = client({"AI_MOCK_MODE": True})
    headers = auth(register(api).json["token"])
    pid = _behind_project(api, database, headers)
    api.application.config["AI_MOCK_MODE"] = False
    def down(*_a, **_k): raise RuntimeError("Groq rate limit reached (HTTP 429). Wait a minute and retry.")
    monkeypatch.setattr(mentor, "generate_json", down)
    failed = api.post(f"/api/projects/{pid}/chat", headers=headers, json={"message": "Help"})
    assert failed.status_code == 503 and "rate limit" in failed.json["error"]
    assert database.mentorChats.count_documents({}) == 0

    seen = {}
    def fake(prompt, payload, **kwargs):
        seen.update(payload=payload, kwargs=kwargs)
        return {"answer": "Finish the API first.", "suggestedNextSteps": ["Write one endpoint"]}
    monkeypatch.setattr(mentor, "generate_json", fake)
    ok = api.post(f"/api/projects/{pid}/chat", headers=headers, json={"message": "Help"})
    assert ok.status_code == 200 and ok.json["reply"]["suggestedNextSteps"] == ["Write one endpoint"]
    assert seen["payload"]["status"]["focus"] and seen["kwargs"]["max_output_tokens"] == m.MENTOR_MAX_OUTPUT_TOKENS
    monkeypatch.setattr(mentor, "generate_json", lambda *_a, **_k: {"wrong": 1})
    assert api.post(f"/api/projects/{pid}/chat", headers=headers, json={"message": "Help"}).status_code == 502


# =========================================================================== HTTP: progress tracking fixes

def test_ticking_tasks_sets_progress_keeps_delayed_and_can_reopen():
    api, database, _ = client({"AI_MOCK_MODE": True})
    headers = auth(register(api).json["token"])
    pid = _behind_project(api, database, headers)
    database.milestones.update_one({"projectId": pid, "order": 1}, {"$set": {"tasks": ["Read papers", "Pick dataset", "Write scope"]}})
    milestone = database.milestones.find_one({"projectId": pid, "order": 1})
    url = f"/api/projects/{pid}/milestones/{milestone['_id']}"
    tasks = milestone["tasks"]

    assert api.patch(url, headers=headers, json={"status": "Delayed"}).status_code == 200
    ticked = api.patch(url, headers=headers, json={"completedTasks": tasks[:1]}).json
    assert ticked["milestone"]["progress"] == 33 and ticked["row"]["id"] == str(milestone["_id"]) and "planAdjustment" in ticked
    assert database.milestones.find_one({"_id": milestone["_id"]})["status"] == "Delayed"   # ticking does not hide "Delayed"

    done = api.patch(url, headers=headers, json={"completedTasks": tasks}).json
    assert done["milestone"]["status"] == "Completed" and done["milestone"]["progress"] == 100
    reopened = api.patch(url, headers=headers, json={"completedTasks": tasks[:-1]}).json   # unticking a finished milestone re-opens it
    assert reopened["milestone"]["status"] == "In Progress" and reopened["milestone"]["progress"] == 67 and reopened["row"]["state"] != "done"


def test_overview_refreshes_a_stale_health_label():
    from bson import ObjectId
    api, database, _ = client({"AI_MOCK_MODE": True})
    headers = auth(register(api).json["token"])
    pid = _behind_project(api, database, headers)
    database.projects.update_one({"_id": ObjectId(pid)}, {"$set": {"health": "On Track"}})
    assert api.get(f"/api/projects/{pid}/progress-overview", headers=headers).json["overview"]["health"] == "Needs Attention"


def test_empty_reviews_do_not_stay_pending_and_not_now_dismisses():
    api, database, _ = client({"AI_MOCK_MODE": True})
    headers = auth(register(api).json["token"])
    pid = _behind_project(api, database, headers, weeks_ago=0)          # on pace: mock proposes nothing
    empty = api.post(f"/api/projects/{pid}/plan-adjustments", headers=headers).json["suggestion"]
    assert empty["proposedChanges"] == []
    assert api.get(f"/api/projects/{pid}/progress-overview", headers=headers).json["overview"]["pendingSuggestion"] is None

    pid = _behind_project(api, database, headers)
    real = api.post(f"/api/projects/{pid}/plan-adjustments", headers=headers).json["suggestion"]
    assert api.get(f"/api/projects/{pid}/progress-overview", headers=headers).json["overview"]["pendingSuggestion"]["id"] == real["id"]
    assert api.post(f"/api/projects/{pid}/plan-adjustments/{real['id']}/dismiss", headers=headers).status_code == 200
    assert api.get(f"/api/projects/{pid}/progress-overview", headers=headers).json["overview"]["pendingSuggestion"] is None
    assert api.post(f"/api/projects/{pid}/plan-adjustments/{real['id']}/apply", headers=headers, json={"confirm": True}).status_code == 409
