"""Security tests for the public endpoints: origin check, rate limiting, CORS."""

from app import db
from app.config import get_settings
from app.ratelimit import SlidingWindowLimiter

CHAT = "/api/chat"


def chat(client, bot, origin=None, message="paid leave?"):
    headers = {"Origin": origin} if origin else {}
    return client.post(CHAT, headers=headers, json={"public_key": bot["public_key"], "message": message})


# ---------- origin check ----------

def test_any_origin_allowed_when_list_is_empty(client, bot, fake_llm):
    assert chat(client, bot, origin="https://anything.example").status_code == 200


def test_disallowed_origin_gets_403(client, bot, fake_llm):
    db.update_bot(bot["id"], {"allowed_origins": ["https://client.example"]})
    response = chat(client, bot, origin="https://evil.example")
    assert response.status_code == 403
    assert chat(client, bot).status_code == 403  # no Origin header at all


def test_allowed_origin_passes(client, bot, fake_llm):
    db.update_bot(bot["id"], {"allowed_origins": ["https://client.example"]})
    assert chat(client, bot, origin="https://client.example").status_code == 200


def test_own_site_is_always_allowed_for_admin_preview_and_demos(client, bot, fake_llm):
    db.update_bot(bot["id"], {"allowed_origins": ["https://client.example"]})
    assert chat(client, bot, origin="http://testserver").status_code == 200
    assert chat(client, bot, origin=get_settings().public_base_url).status_code == 200


# ---------- rate limit ----------

def test_rate_limit_returns_429_with_friendly_message(client, bot, fake_llm, monkeypatch):
    monkeypatch.setenv("RATE_LIMIT_PER_MIN", "3")
    get_settings.cache_clear()
    statuses = [chat(client, bot).status_code for _ in range(4)]
    assert statuses == [200, 200, 200, 429]
    assert "too fast" in chat(client, bot).json()["detail"]


def test_rate_limit_is_per_bot(client, bot, fake_llm, monkeypatch):
    monkeypatch.setenv("RATE_LIMIT_PER_MIN", "1")
    get_settings.cache_clear()
    other_bot = db.create_bot(name="Other", public_key="pk_other", admin_key_hash="x")
    assert chat(client, bot).status_code == 200
    assert chat(client, other_bot).status_code == 200
    assert chat(client, bot).status_code == 429


def test_sliding_window_frees_up_after_window(monkeypatch):
    limiter = SlidingWindowLimiter(window_seconds=60)
    clock = [1000.0]
    monkeypatch.setattr("app.ratelimit.time.monotonic", lambda: clock[0])
    assert limiter.allow("k", 2) and limiter.allow("k", 2)
    assert not limiter.allow("k", 2)
    clock[0] += 61
    assert limiter.allow("k", 2)


# ---------- CORS ----------

def test_public_endpoints_allow_cross_origin(client, bot):
    preflight = client.options(
        CHAT,
        headers={
            "Origin": "https://client.example",
            "Access-Control-Request-Method": "POST",
            "Access-Control-Request-Headers": "content-type",
        },
    )
    assert preflight.status_code == 200
    assert preflight.headers["access-control-allow-origin"] == "*"

    config = client.get(f"/api/widget/config?key={bot['public_key']}", headers={"Origin": "https://client.example"})
    assert config.headers["access-control-allow-origin"] == "*"


def test_admin_routes_have_no_cors_headers(client, bot, admin_headers):
    response = client.get(
        f"/api/admin/bots/{bot['id']}", headers={**admin_headers, "Origin": "https://evil.example"}
    )
    assert "access-control-allow-origin" not in response.headers


# ---------- public widget/demo endpoints ----------

def test_widget_config_returns_branding_only(client, bot):
    body = client.get(f"/api/widget/config?key={bot['public_key']}").json()
    assert body == {
        "name": "Test Bot",
        "brand_color": "#4F46E5",
        "logo_url": None,
        "welcome_message": bot["welcome_message"],
    }
    assert client.get("/api/widget/config?key=pk_nope").status_code == 404


def test_demo_keys_hidden_unless_demo_mode(client, monkeypatch, tmp_path):
    (tmp_path / "data" / "demo_keys.json").write_text('{"hr": {"public_key": "pk_demo"}}')
    assert client.get("/api/demo/keys").status_code == 404
    monkeypatch.setenv("DEMO_MODE", "true")
    get_settings.cache_clear()
    assert client.get("/api/demo/keys").json() == {"hr": {"public_key": "pk_demo"}}


def test_static_pages_are_served(client):
    assert client.get("/widget.js").headers["content-type"].startswith("application/javascript")
    assert client.get("/admin").status_code == 200
    assert client.get("/").status_code == 200
