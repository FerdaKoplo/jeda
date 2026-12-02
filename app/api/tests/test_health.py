"""Smoke test for the healthcheck endpoint."""


def test_health_check(client):
    """Ensure /api/v1/health responds with HTTP 200."""
    response = client.get("/api/v1/health")
    assert response.status_code == 200
    assert response.get_json() == {"status": "ok", "service": "jeda-api"}
