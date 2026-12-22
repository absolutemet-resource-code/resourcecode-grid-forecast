from app.security import hash_password, password_problem, verify_password
from conftest import PASSWORD, csrf, login


def test_password_hash_is_argon2_and_verifies():
    h = hash_password("a-long-password-1")
    assert h.startswith("$argon2id$")
    assert verify_password("a-long-password-1", h)
    assert not verify_password("wrong-password-1", h)
    assert not verify_password("anything", None)


def test_password_rules():
    assert password_problem("short1")
    assert password_problem("onlyletterslong")
    assert password_problem("good-password-42") is None


def test_needs_sign_in(client):
    client.cookies.clear()
    assert client.get("/api/meta").status_code == 401


def test_login_sets_httponly_cookie(client):
    r = login(client, "viewer")
    assert r.status_code == 200
    sc = r.headers.get("set-cookie", "").lower()
    assert "ogfs_session=" in sc and "httponly" in sc and "samesite=strict" in sc


def test_post_without_csrf_is_refused(client):
    login(client, "admin")
    assert client.post("/api/alerts/evaluate").status_code == 403


def test_roles_are_enforced_in_backend(client):
    login(client, "viewer")
    h = csrf(client)
    assert client.get("/api/users").status_code == 403
    assert client.put("/api/thresholds", json={}, headers=h).status_code == 403
    assert client.post("/api/alerts/1/acknowledge", json={}, headers=h).status_code == 403
    login(client, "operator")
    assert client.get("/api/users").status_code == 403
    login(client, "admin")
    assert client.get("/api/users").status_code == 200


def test_lockout_after_failed_logins(client):
    for _ in range(3):
        assert login(client, "operator", "wrong-password-0").status_code == 401
    # locked now, even with the right password
    assert login(client, "operator", PASSWORD).status_code == 429


def test_audit_log_records_logins(client):
    login(client, "admin")
    rows = client.get("/api/audit").json()
    actions = {r["action"] for r in rows}
    assert {"login", "login_failed", "login_blocked"} <= actions


def test_logout_ends_session(client):
    login(client, "admin")
    assert client.post("/api/auth/logout", headers=csrf(client)).status_code == 200
    assert client.get("/api/auth/me").status_code == 401


def test_security_headers(client):
    r = client.get("/api/health")
    assert "frame-ancestors 'none'" in r.headers.get("content-security-policy", "")
    assert r.headers.get("x-content-type-options") == "nosniff"


def test_unknown_api_path_is_404_not_the_web_page(client):
    login(client, "admin")
    assert client.get("/api/does-not-exist").status_code == 404
