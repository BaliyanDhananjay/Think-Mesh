from dotenv import dotenv_values

from scripts.setup_env import create_local_env


def test_setup_generates_secrets_and_uses_selected_ports(tmp_path, monkeypatch):
    monkeypatch.setattr("scripts.setup_env.available_port", lambda port: port + 1)
    target = tmp_path / ".env"
    assert create_local_env(target)
    values = dotenv_values(target)
    assert len(values["POSTGRES_PASSWORD"]) >= 32
    assert values["POSTGRES_PASSWORD"] != values["REDIS_PASSWORD"]
    assert "localhost:5433/thinkmesh" in values["DATABASE_URL"]
    assert values["FRONTEND_URL"] == "http://localhost:5174"
    assert values["LLM_API_KEY"] == ""


def test_setup_never_overwrites_existing_configuration(tmp_path):
    target = tmp_path / ".env"
    target.write_text("EXISTING=value\n", encoding="utf-8")
    assert not create_local_env(target)
    assert target.read_text(encoding="utf-8") == "EXISTING=value\n"
