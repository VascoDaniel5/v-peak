import asyncio
import base64
import json
import time
import unittest
from datetime import datetime, timedelta, timezone

from itsdangerous import TimestampSigner
from sqlalchemy.pool import StaticPool
from sqlmodel import Session, SQLModel, create_engine, select

from app.auth import (
    LOGIN_WINDOW_SECONDS,
    MAX_LOGIN_ATTEMPTS,
    _failed_login_attempts,
    clear_failed_logins,
    is_rate_limited,
    record_failed_login,
)
from app.config import SECRET_KEY
from app.database import get_session
from app.main import app
from app.models import CardioSession, Exercise, Workout, WorkoutExercise, WorkoutSet
from app.services.io_handler import _csv_safe, export_cardio_csv, export_workouts_csv
from app.services.pr_calculator import (
    effective_load,
    estimate_1rm,
    get_batch_exercise_stats,
    get_exercise_full_stats,
    is_new_pr,
    recalculate_bodyweight_prs_for_workout,
    resolve_workout_bodyweight,
)
from app.utils import format_set_weight, safe_redirect


def make_auth_cookie() -> str:
    payload = base64.b64encode(json.dumps({"authenticated": True, "user": "admin"}).encode("utf-8"))
    return "vpeak_session=" + TimestampSigner(SECRET_KEY).sign(payload).decode("utf-8")


async def asgi_request(
    method: str,
    path: str,
    *,
    query: str = "",
    cookie: str | None = None,
    raw_body: bytes = b"",
    content_type: str | None = None,
) -> tuple[int, dict[str, str], str]:
    status = 0
    headers_out: dict[str, str] = {}
    body = bytearray()

    req_headers: list[tuple[bytes, bytes]] = []
    if cookie:
        req_headers.append((b"cookie", cookie.encode("utf-8")))
    if content_type:
        req_headers.append((b"content-type", content_type.encode("utf-8")))

    scope = {
        "type": "http",
        "asgi": {"version": "3.0"},
        "http_version": "1.1",
        "method": method,
        "scheme": "http",
        "path": path,
        "raw_path": path.encode("utf-8"),
        "query_string": query.encode("utf-8"),
        "headers": req_headers,
        "client": ("127.0.0.1", 12345),
        "server": ("127.0.0.1", 8000),
    }

    sent = False

    async def receive():
        nonlocal sent
        if not sent:
            sent = True
            return {"type": "http.request", "body": raw_body, "more_body": False}
        await asyncio.sleep(3600)
        return {"type": "http.disconnect"}

    async def send(msg):
        nonlocal status
        if msg["type"] == "http.response.start":
            status = msg["status"]
            headers_out.update({k.decode().lower(): v.decode() for k, v in msg.get("headers", [])})
        elif msg["type"] == "http.response.body":
            body.extend(msg.get("body", b""))

    await app(scope, receive, send)
    return status, headers_out, body.decode("utf-8", errors="replace")


class VPeakBaseTestCase(unittest.TestCase):
    """Runs every test against an isolated in-memory SQLite DB (never touches workouts.db)."""

    def setUp(self):
        self.engine = create_engine(
            "sqlite:///:memory:",
            connect_args={"check_same_thread": False},
            poolclass=StaticPool,
        )
        SQLModel.metadata.create_all(self.engine)

        def override_session():
            with Session(self.engine) as session:
                yield session

        app.dependency_overrides[get_session] = override_session
        self.cookie = make_auth_cookie()
        _failed_login_attempts.clear()

    def tearDown(self):
        app.dependency_overrides.clear()
        self.engine.dispose()
        _failed_login_attempts.clear()

    def request(self, method: str, path: str, **kwargs):
        return asyncio.run(asgi_request(method, path, **kwargs))


class TestSecurityAndAuth(VPeakBaseTestCase):
    def test_auth_guard_redirects_html_and_rejects_api(self):
        status, headers, _ = self.request("GET", "/exercises")
        self.assertEqual(status, 303)
        self.assertIn("/login?next=", headers.get("location", ""))
        self.assertEqual(headers.get("x-frame-options"), "DENY")
        self.assertEqual(headers.get("x-content-type-options"), "nosniff")

        status_api, headers_api, _ = self.request("GET", "/api/progress/1")
        self.assertEqual(status_api, 401)
        self.assertEqual(headers_api.get("referrer-policy"), "strict-origin-when-cross-origin")

    def test_safe_redirect_blocks_open_redirects(self):
        self.assertEqual(safe_redirect("/cardio?new=1"), "/cardio?new=1")
        self.assertEqual(safe_redirect("//evil.com/phish"), "/")
        self.assertEqual(safe_redirect("https://evil.com"), "/")
        self.assertEqual(safe_redirect("", fallback="/cardio"), "/cardio")

    def test_rate_limiter_enforces_limit_and_prunes_stale_ips(self):
        stale_ip = "10.0.0.1"
        active_ip = "10.0.0.2"
        _failed_login_attempts[stale_ip] = [time.time() - LOGIN_WINDOW_SECONDS - 60]

        for _ in range(MAX_LOGIN_ATTEMPTS):
            record_failed_login(active_ip)

        self.assertNotIn(stale_ip, _failed_login_attempts)
        self.assertTrue(is_rate_limited(active_ip))
        clear_failed_logins(active_ip)
        self.assertFalse(is_rate_limited(active_ip))


class TestBodyweightAndPRCalculations(VPeakBaseTestCase):
    def test_effective_load_and_display_formatting(self):
        self.assertEqual(effective_load(0.0, is_bodyweight=True, bodyweight=70.0), 70.0)
        self.assertEqual(effective_load(12.5, is_bodyweight=True, bodyweight=70.0), 82.5)
        self.assertEqual(effective_load(-15.0, is_bodyweight=True, bodyweight=70.0), 55.0)
        self.assertEqual(format_set_weight(0.0, True, 68.0), "BW (68kg)")
        self.assertEqual(format_set_weight(10.0, True, 68.5), "BW (68.5kg) + 10")
        self.assertEqual(format_set_weight(-15.0, True, 68.0), "BW (68kg) - 15")
        self.assertEqual(format_set_weight(80.0, False, 68.0), "80")

    def test_bodyweight_fallback_and_pr_recalculation(self):
        t0 = datetime(2026, 12, 10, 18, 0, tzinfo=timezone.utc)
        t1 = t0 + timedelta(days=3)

        with Session(self.engine) as sess:
            ex = Exercise(name="Pull Ups", muscle_group="Back", machine_type="Bodyweight")
            w_prev = Workout(title="Pull", started_at=t0, bodyweight=67.0, is_completed=True)
            w_curr = Workout(title="Pull", started_at=t1, bodyweight=None, is_completed=True)
            sess.add_all([ex, w_prev, w_curr])
            sess.flush()

            # w_curr has no BW yet -> falls back to w_prev's 67.0 kg
            self.assertEqual(resolve_workout_bodyweight(sess, w_curr), 67.0)

            we1 = WorkoutExercise(workout_id=w_prev.id, exercise_id=ex.id, order_index=1)
            we2 = WorkoutExercise(workout_id=w_curr.id, exercise_id=ex.id, order_index=1)
            sess.add_all([we1, we2])
            sess.flush()

            s1 = WorkoutSet(workout_exercise_id=we1.id, set_number=1, weight=0.0, reps=10, set_type="Failure", is_pr=True)
            s2 = WorkoutSet(workout_exercise_id=we2.id, set_number=1, weight=0.0, reps=10, set_type="Failure", is_pr=False)
            sess.add_all([s1, s2])
            sess.commit()

            # Same reps at fallback 67kg -> not a new PR
            self.assertFalse(is_new_pr(sess, ex.id, 0.0, 10, exclude_set_id=s2.id, workout=w_curr))

            # Update w_curr bodyweight to 70kg -> 70kg x 10 beats 67kg x 10 -> becomes PR!
            w_curr.bodyweight = 70.0
            sess.add(w_curr)
            sess.flush()
            recalculate_bodyweight_prs_for_workout(sess, w_curr)
            sess.commit()
            sess.refresh(s2)
            self.assertTrue(s2.is_pr)

            # Batch stats match full stats
            batch = get_batch_exercise_stats(sess, [ex.id])
            full = get_exercise_full_stats(sess, ex.id)
            self.assertEqual(batch[ex.id]["best_1rm"], full["best_1rm"])
            self.assertEqual(full["best_reps"], 10)
            self.assertEqual(full["best_1rm"], estimate_1rm(70.0, 10))


class TestSetApiAndOfflineSync(VPeakBaseTestCase):
    def test_set_api_crud_validation_and_pr_edit(self):
        with Session(self.engine) as sess:
            ex = Exercise(name="Bench Press", muscle_group="Chest", machine_type="Free Weight")
            w = Workout(title="Push", is_completed=False)
            sess.add_all([ex, w])
            sess.flush()
            we = WorkoutExercise(workout_id=w.id, exercise_id=ex.id, order_index=1)
            sess.add(we)
            sess.commit()
            we_id = we.id

        # Malformed JSON -> 422
        s_bad, _, _ = self.request(
            "POST",
            f"/api/workout-exercises/{we_id}/sets",
            cookie=self.cookie,
            raw_body=b"{not-json",
            content_type="application/json",
        )
        self.assertEqual(s_bad, 422)

        # Log Failure set with European comma decimal -> 200 & PR
        s1, _, b1 = self.request(
            "POST",
            f"/api/workout-exercises/{we_id}/sets",
            cookie=self.cookie,
            raw_body=json.dumps({"weight": "82,5", "reps": "8", "set_type": "Failure"}).encode(),
            content_type="application/json",
        )
        self.assertEqual(s1, 200)
        created = json.loads(b1)
        self.assertEqual(created["weight"], 82.5)
        self.assertTrue(created["is_pr"])

        # Edit same PR set without losing PR flag (exclude_set_id fix)
        s_ed, _, b_ed = self.request(
            "POST",
            f"/api/sets/{created['id']}/edit",
            cookie=self.cookie,
            raw_body=json.dumps({"weight": "82.5", "reps": "9", "set_type": "Failure"}).encode(),
            content_type="application/json",
        )
        self.assertEqual(s_ed, 200)
        edited = json.loads(b_ed)
        self.assertEqual(edited["reps"], 9)
        self.assertTrue(edited["is_pr"])

        # Log Cluster set
        s2, _, b2 = self.request(
            "POST",
            f"/api/workout-exercises/{we_id}/sets",
            cookie=self.cookie,
            raw_body=json.dumps({"weight": "90", "set_type": "Cluster", "cluster_reps": ["2", "2", "2"]}).encode(),
            content_type="application/json",
        )
        self.assertEqual(s2, 200)
        cluster_set = json.loads(b2)
        self.assertEqual(cluster_set["reps"], 6)
        self.assertEqual(cluster_set["cluster_reps"], "2,2,2")

        # Delete first set -> remaining set renumbered to #1
        s_del, _, b_del = self.request("DELETE", f"/api/sets/{created['id']}", cookie=self.cookie)
        self.assertEqual(s_del, 200)
        remaining = json.loads(b_del)["sets"]
        self.assertEqual(len(remaining), 1)
        self.assertEqual(remaining[0]["set_number"], 1)

    def test_offline_sync_is_idempotent(self):
        payload = {
            "workouts": [{
                "client_sync_id": "offline-w-1",
                "title": "Upper",
                "location": "Home Gym",
                "started_at": "2026-12-20T18:00",
                "duration_minutes": 50,
                "bodyweight": "70",
                "exercises": [{
                    "name": "Dips",
                    "muscle_group": "Chest",
                    "machine_type": "Bodyweight",
                    "sets": [{"weight": "10", "reps": "8", "set_type": "Failure"}],
                }],
            }],
            "cardio": [{
                "client_sync_id": "offline-c-1",
                "activity_type": "Treadmill",
                "started_at": "2026-12-20T19:00",
                "duration_minutes": 20,
                "distance_km": "2,5",
                "workout_client_sync_id": "offline-w-1",
            }],
        }
        raw = json.dumps(payload).encode("utf-8")

        s1, _, b1 = self.request("POST", "/api/sync", cookie=self.cookie, raw_body=raw, content_type="application/json")
        s2, _, b2 = self.request("POST", "/api/sync", cookie=self.cookie, raw_body=raw, content_type="application/json")
        self.assertEqual(s1, 200)
        self.assertEqual(s2, 200)
        self.assertEqual(json.loads(b1), {"synced_workout_ids": ["offline-w-1"], "synced_cardio_ids": ["offline-c-1"]})
        self.assertEqual(json.loads(b2), json.loads(b1))

        with Session(self.engine) as sess:
            workouts = sess.exec(select(Workout)).all()
            cardios = sess.exec(select(CardioSession)).all()
            sets = sess.exec(select(WorkoutSet)).all()
            self.assertEqual(len(workouts), 1)
            self.assertEqual(len(cardios), 1)
            self.assertEqual(cardios[0].workout_id, workouts[0].id)
            self.assertEqual(cardios[0].distance_km, 2.5)
            self.assertTrue(sets[0].is_pr)


class TestCsvExportSafety(VPeakBaseTestCase):
    def test_csv_formula_injection_is_escaped(self):
        self.assertEqual(_csv_safe("=HYPERLINK(\"http://evil\")"), "'=HYPERLINK(\"http://evil\")")
        self.assertEqual(_csv_safe("+1+1"), "'+1+1")
        self.assertEqual(_csv_safe("Push Day"), "Push Day")

        with Session(self.engine) as sess:
            w = Workout(title="=EVIL()", notes="@cmd", is_completed=True)
            c = CardioSession(activity_type="Run", duration_minutes=20, distance_km=3.0, notes="-formula")
            sess.add_all([w, c])
            sess.commit()

            w_csv = export_workouts_csv(sess)
            c_csv = export_cardio_csv(sess)
            self.assertIn("'=EVIL()", w_csv)
            self.assertIn("'@cmd", w_csv)
            self.assertIn("'-formula", c_csv)


if __name__ == "__main__":
    unittest.main()
