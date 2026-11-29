"""Canvas assignment rows carry the dates a sheet needs to say when work was assigned.
Canvas has no "assigned on" field: `unlock_at` ("Available from") is the closest when a
teacher sets it, and `created_at` is the fallback."""
from __future__ import annotations

import json

from fridgesheet.canvas import Canvas
from fridgesheet.config import Settings


class _Resp:
    def __init__(self, payload):
        self.status = 200
        self.headers = {}
        self._payload = payload

    def text(self):
        return "while(1);" + json.dumps(self._payload)


class _Request:
    """Answers the three endpoints assignments() hits, by URL substring."""

    def __init__(self):
        self.routes = {
            "/assignment_groups": [{"id": 7, "name": "Homework", "group_weight": 10}],
            "/students/submissions": [{"assignment_id": 1, "score": None, "workflow_state": "unsubmitted"}],
            "/assignments": [{
                "id": 1, "name": "WS 1", "due_at": "2026-09-10T03:59:00Z", "unlock_at": "2026-09-03T13:00:00Z",
                "created_at": "2026-08-18T15:22:00Z", "points_possible": 5, "submission_types": ["online_upload"],
                "assignment_group_id": 7, "published": True,
            }],
        }

    def get(self, url, params=None, headers=None):
        for key, payload in self.routes.items():
            if url.endswith(key):
                return _Resp(payload)
        raise AssertionError(f"unexpected URL {url}")


class _Ctx:
    request = _Request()


def test_assignment_rows_include_unlock_and_created_in_local_time():
    cv = Canvas(_Ctx(), Settings())
    (row,) = cv.assignments(1, 99)
    assert row["unlock_at"] == "2026-09-03T09:00:00-04:00"
    assert row["created_at"] == "2026-08-18T11:22:00-04:00"
    assert row["due_at"] == "2026-09-09T23:59:00-04:00"


def _with_lock(**fields):
    ctx = _Ctx()
    ctx.request = _Request()
    a = dict(ctx.request.routes["/assignments"][0], **fields)
    ctx.request.routes["/assignments"] = [a]
    return ctx


def test_an_open_assignment_carries_lock_at_in_local_time_and_no_reason():
    cv = Canvas(_with_lock(locked_for_user=False, lock_at="2026-09-12T03:59:59Z"), Settings())
    (row,) = cv.assignments(1, 99)
    assert row["lock_at"] == "2026-09-11T23:59:59-04:00"
    assert row["locked"] is False and row["lock_reason"] is None


def test_lock_reason_is_derived_from_the_shape_of_lock_info():
    # The four shapes an observer account actually sees, captured from a real payload.
    shapes = {
        "closed": {"lock_at": "2026-09-05T03:59:59Z", "can_view": True, "asset_string": "assignment_1"},
        "not_yet": {"unlock_at": "2026-09-30T04:00:00Z", "can_view": True, "asset_string": "assignment_1"},
        "module": {"context_module": {"id": 5, "name": "Unit 2"}, "asset_string": "assignment_1"},
        "no_permission": {"missing_permission": "participate_as_student", "asset_string": "quizzes:quiz_1"},
        "other": {"asset_string": "assignment_1"},
    }
    for want, info in shapes.items():
        cv = Canvas(_with_lock(locked_for_user=True, lock_info=info), Settings())
        (row,) = cv.assignments(1, 99)
        assert (row["locked"], row["lock_reason"]) == (True, want), want


def test_a_payload_without_lock_fields_reports_nothing_rather_than_unlocked():
    cv = Canvas(_Ctx(), Settings())
    (row,) = cv.assignments(1, 99)
    assert row["lock_at"] is None and row["locked"] is None and row["lock_reason"] is None


def test_observer_staff_fallback_is_quiet(caplog):
    """A parent (observer) account is always refused /courses/:id/users, so falling back to the
    course's teachers include is the normal path, not a problem: it must not print at INFO, where
    a new household reads one line per course on every launch as an error."""
    cv = Canvas(_Ctx(), Settings())

    def refused(path, **params):
        raise RuntimeError('403 {"errors":[{"message":"user not authorized to perform that action"}]}')

    cv.get_all = refused
    cv.get = lambda path, **params: {"teachers": [{"display_name": "Ms. Rivera"}]}
    with caplog.at_level("INFO", logger="fridgesheet.canvas"):
        staff = cv.people(59640)
    assert staff == [{"name": "Ms. Rivera", "email": None, "roles": ["TeacherEnrollment"]}]
    assert [r for r in caplog.records if r.levelno >= 20] == []


def test_no_staff_list_at_all_still_warns(caplog):
    cv = Canvas(_Ctx(), Settings())

    def refused(path, **params):
        raise RuntimeError("403 refused")

    cv.get_all = refused
    cv.get = refused
    with caplog.at_level("INFO", logger="fridgesheet.canvas"):
        assert cv.people(59640) == []
    assert [r.levelname for r in caplog.records] == ["WARNING"]
