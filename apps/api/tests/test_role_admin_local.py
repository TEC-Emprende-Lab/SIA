import pytest

from app.role_admin import Request


def test_rejects_invalid_role_before_connecting():
    with pytest.raises(ValueError, match="role"):
        Request("grant", "u1", "identity", "Invalid", "operator", "change")
