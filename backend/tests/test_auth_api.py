import pytest

pytestmark = pytest.mark.integration


def test_registration_login_rotation_and_logout(account_client):
    client, email = account_client
    credentials = {"email": email, "password": "valid-test-passphrase"}
    base = "/api/v1/auth"
    register = client.post(f"{base}/register", json=credentials)
    assert register.status_code == 201, register.text
    assert set(register.json()) == {"id", "email", "created_at"}
    assert client.post(f"{base}/register", json=credentials).status_code == 409
    assert client.get(f"{base}/me").status_code == 401
    first = client.post(f"{base}/login", json=credentials)
    assert first.status_code == 200, first.text
    old = first.json()
    headers = {"Authorization": f"Bearer {old['access_token']}"}
    assert client.get(f"{base}/me", headers=headers).json()["email"] == email
    assert client.get(f"{base}/research-settings").status_code == 401
    config = client.get(f"{base}/research-settings", headers=headers)
    assert config.status_code == 200
    assert set(config.json()) == {"provider", "model", "max_output_tokens", "configured"}
    rotated = client.post(f"{base}/refresh", json={"refresh_token": old["refresh_token"]})
    assert rotated.status_code == 200, rotated.text
    assert client.get(f"{base}/me", headers=headers).status_code == 401
    assert (
        client.post(f"{base}/refresh", json={"refresh_token": old["refresh_token"]}).status_code
        == 401
    )
    new = rotated.json()
    headers = {"Authorization": f"Bearer {new['access_token']}"}
    assert client.post(f"{base}/logout", headers=headers).status_code == 204
    assert client.get(f"{base}/me", headers=headers).status_code == 401
    assert (
        client.post(f"{base}/refresh", json={"refresh_token": new["refresh_token"]}).status_code
        == 401
    )


def test_invalid_input_does_not_echo_password(account_client):
    client, email = account_client
    response = client.post(
        "/api/v1/auth/register", json={"email": email, "password": "tiny-secret"}
    )
    assert response.status_code == 422
    assert "tiny-secret" not in response.text
