#!/usr/bin/env bash
# Disposable internal-network containers only. Never accepts an external DB URL.
set -euo pipefail
ROOT=$(cd "$(dirname "$0")/../.." && pwd)
TAG="sia-bff-it-$$-$RANDOM"
NET="$TAG-net"; DB="$TAG-db"; API="$TAG-api"
API_IMAGE=${SIA_TEST_API_IMAGE:-127.0.0.1:5005/sia-staging-api:8a0650f}
WEB_IMAGE=${SIA_TEST_WEB_IMAGE:-sia-web-role-local-check:latest}
cleanup() { docker rm -f "$API" "$DB" >/dev/null 2>&1 || true; docker network rm "$NET" >/dev/null 2>&1 || true; }
trap cleanup EXIT
docker network create --internal "$NET" >/dev/null
docker run --pull=never -d --name "$DB" --network "$NET" --network-alias db \
  -e POSTGRES_USER=sia_test -e POSTGRES_PASSWORD=synthetic_test_password \
  -e POSTGRES_DB=sia_test postgres:16-alpine >/dev/null
for i in $(seq 1 60); do
  if docker exec "$DB" pg_isready -U sia_test -d sia_test >/dev/null 2>&1; then break; fi
  sleep 1
done
docker exec "$DB" pg_isready -U sia_test -d sia_test >/dev/null
common=(--network "$NET" -e SIA_ENVIRONMENT=test -e SIA_DATABASE_URL='postgresql+asyncpg://sia_test:synthetic_test_password@db:5432/sia_test' -e SIA_CLERK_ISSUER=synthetic-issuer -e SIA_CLERK_AUDIENCE=sia -e SIA_CLERK_SECRET_KEY=synthetic-only-key-not-for-production-123456 -v "$ROOT/apps/api/app:/app/app:ro" -v "$ROOT/apps/api/alembic:/app/alembic:ro" -v "$ROOT/apps/api/alembic.ini:/app/alembic.ini:ro")
docker run --pull=never --rm "${common[@]}" --entrypoint /app/.venv/bin/alembic "$API_IMAGE" upgrade head
docker exec -i "$DB" psql -v ON_ERROR_STOP=1 -U sia_test -d sia_test <<'SQL'
INSERT INTO users (id,clerk_user_id,email,role,created_at,updated_at) VALUES ('synthetic-user','synthetic-sub','test@example.org','Gestor',now(),now());
INSERT INTO user_role_grants (id,user_id,role,created_at,revoked_at) VALUES ('synthetic-grant','synthetic-user','Coordinadora',now(),null);
SQL
docker run --pull=never -d --name "$API" --network-alias api "${common[@]}" --entrypoint /app/.venv/bin/uvicorn "$API_IMAGE" app.main:app --host 0.0.0.0 --port 8000 >/dev/null
# Harness retries connection by checking API from inside the same isolated network.
for i in $(seq 1 60); do
  if docker exec "$API" /app/.venv/bin/python -c "import urllib.request; urllib.request.urlopen('http://localhost:8000/readyz', timeout=1)" >/dev/null 2>&1; then break; fi
  sleep 1
done
docker exec "$API" /app/.venv/bin/python -c "import urllib.request; assert urllib.request.urlopen('http://localhost:8000/readyz').status == 200"
run_web() { docker run --pull=never --rm --network "$NET" -e SIA_API_URL=http://api:8000 -e SIA_CLERK_AUDIENCE=sia -v "$ROOT/apps/web/app:/src/apps/web/app:ro" -v "$ROOT/tests/postgres/bff-role-integration.cjs:/test.cjs:ro" --entrypoint node "$WEB_IMAGE" /test.cjs "$1"; }
run_web before
docker exec "$DB" psql -v ON_ERROR_STOP=1 -U sia_test -d sia_test -c "UPDATE user_role_grants SET revoked_at=now() WHERE id='synthetic-grant' AND revoked_at IS NULL;"
run_web after
