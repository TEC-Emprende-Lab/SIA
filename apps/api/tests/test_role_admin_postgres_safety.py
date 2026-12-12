import pytest
from test_role_admin_postgres import validate_container, validate_harness_environment


@pytest.mark.parametrize(
    "url",
    [
        "postgresql+asyncpg://postgres:synthetic-only@127.0.0.1:5432/sia_role_admin_test",
        "postgresql+asyncpg:///sia_role_admin_test?host=/tmp/fake",
        "",
    ],
)
def test_external_database_urls_are_rejected_before_start(monkeypatch, url):
    monkeypatch.setenv("SIA_ROLE_ADMIN_TEST_URL", url)
    with pytest.raises(ValueError, match="external"):
        validate_harness_environment()


@pytest.mark.parametrize("field", ["id", "name", "network", "mount"])
def test_unverified_container_is_rejected(field):
    info = {
        "Id": "owned",
        "Name": "/owned",
        "HostConfig": {"NetworkMode": "none"},
        "Mounts": [{"Destination": "/socket", "Source": "/private", "RW": True}],
    }
    if field == "id":
        info["Id"] = "other"
    elif field == "name":
        info["Name"] = "/other"
    elif field == "network":
        info["HostConfig"]["NetworkMode"] = "bridge"
    else:
        info["Mounts"][0]["Source"] = "/other"
    with pytest.raises(RuntimeError, match="isolation"):
        validate_container(info, "owned", "owned", "/private")
