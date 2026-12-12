import importlib.util
from pathlib import Path

import pytest
import sqlalchemy as sa
from alembic.migration import MigrationContext
from alembic.operations import Operations
from sqlalchemy.exc import IntegrityError


def test_additive_migration_preserves_users_and_limits_active_grants():
    path = Path(__file__).parents[1] / "alembic/versions/014_user_role_grants.py"
    spec = importlib.util.spec_from_file_location("role_grants_migration", path)
    migration = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(migration)
    engine = sa.create_engine("sqlite:///:memory:")
    with engine.begin() as conn:
        conn.exec_driver_sql(
            "CREATE TABLE users (id VARCHAR(36) PRIMARY KEY, role VARCHAR(32) NOT NULL)"
        )
        conn.exec_driver_sql("INSERT INTO users VALUES ('user-1', 'Gestor')")
        with Operations.context(MigrationContext.configure(conn)):
            migration.upgrade()
        assert (
            conn.exec_driver_sql("SELECT role FROM users WHERE id='user-1'").scalar_one()
            == "Gestor"
        )
        conn.exec_driver_sql(
            "INSERT INTO user_role_grants VALUES ('g1','user-1','Coordinadora',CURRENT_TIMESTAMP,NULL)"
        )
        with pytest.raises(IntegrityError), conn.begin_nested():
            conn.exec_driver_sql(
                "INSERT INTO user_role_grants VALUES ('g2','user-1','Coordinadora',CURRENT_TIMESTAMP,NULL)"
            )
        conn.exec_driver_sql(
            "UPDATE user_role_grants SET revoked_at=CURRENT_TIMESTAMP WHERE id='g1'"
        )
        conn.exec_driver_sql(
            "INSERT INTO user_role_grants VALUES ('g2','user-1','Coordinadora',CURRENT_TIMESTAMP,NULL)"
        )


@pytest.mark.parametrize("with_grant", [False, True])
def test_downgrade_is_blocked_and_preserves_grants(with_grant):
    path = Path(__file__).parents[1] / "alembic/versions/014_user_role_grants.py"
    spec = importlib.util.spec_from_file_location("role_grants_downgrade", path)
    migration = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(migration)
    engine = sa.create_engine("sqlite:///:memory:")
    with engine.begin() as conn:
        conn.exec_driver_sql("CREATE TABLE users (id VARCHAR(36) PRIMARY KEY)")
        conn.exec_driver_sql("INSERT INTO users VALUES ('user-1')")
        with Operations.context(MigrationContext.configure(conn)):
            migration.upgrade()
            if with_grant:
                conn.exec_driver_sql(
                    "INSERT INTO user_role_grants VALUES "
                    "('g1','user-1','Gestor',CURRENT_TIMESTAMP,CURRENT_TIMESTAMP)"
                )
            with pytest.raises(RuntimeError, match="downgrade 014 is disabled"):
                migration.downgrade()
        assert conn.exec_driver_sql("SELECT count(*) FROM user_role_grants").scalar_one() == int(
            with_grant
        )
    engine.dispose()
