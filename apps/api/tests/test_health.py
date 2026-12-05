from fastapi.testclient import TestClient

from faxfhir_api.main import create_app


def test_healthz() -> None:
    client = TestClient(create_app())
    response = client.get("/healthz")
    assert response.status_code == 200
    assert response.json() == {"status": "ok"}


def test_readyz_reports_versions() -> None:
    client = TestClient(create_app())
    body = client.get("/readyz").json()
    assert body["status"] == "ok"
    assert "schema_version" in body
