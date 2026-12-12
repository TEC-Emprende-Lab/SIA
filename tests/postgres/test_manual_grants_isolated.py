"""Run directly: isolated networkless PostgreSQL; no external DB URL accepted."""
import os
from pathlib import Path
import subprocess
import time
import uuid
import tempfile
import shutil
from urllib.parse import quote

ROOT = Path(__file__).resolve().parents[2]
API = ROOT / 'apps/api'
SQL = Path(__file__).with_name('manual_grants_014.sql').read_text()
name = 'sia-manual-grants-' + uuid.uuid4().hex[:12]

def call(args, **kw):
    return subprocess.run(args, text=True, capture_output=True, **kw)

def psql(sql, ok=True, ids=('target','pulso','solera','test-os-operator'), enabled=True, database='postgres'):
    args = ['docker','exec','-i',name,'psql','-X','-q','-t','-A','-h','/socket','-v','ON_ERROR_STOP=1','-U','postgres','-d','postgres']
    for k, v in zip(('target_id','pulso_id','solera_id','os_operator'), ids):
        args += ['-v', f'{k}={v}']
    args += ['-v', 'target_email=tecemprendelab@gmail.com', '-v', f'expected_database={database}']
    if enabled: args += ['-v', 'allow_manual_014=true']
    p = call(args, input=sql)
    if (p.returncode == 0) != ok:
        raise AssertionError(f'psql unexpected result {p.returncode}: {p.stderr}')
    return p.stdout.strip(), p.stderr

def main():
    socket = tempfile.mkdtemp(prefix='sia-pg-', dir=os.environ['TMPDIR'])
    os.chmod(socket, 0o777)
    start = call(['docker','run','-d','--name',name,'--network','none','--tmpfs','/var/lib/postgresql/data','-v',f'{socket}:/socket','-e','POSTGRES_HOST_AUTH_METHOD=trust','postgres:15-alpine','-c','unix_socket_directories=/var/run/postgresql,/socket'])
    assert start.returncode == 0, start.stderr
    try:
        for _ in range(60):
            if call(['docker','exec',name,'pg_isready','-h','/socket','-U','postgres']).returncode == 0: break
            time.sleep(.5)
        else: raise RuntimeError('isolated PostgreSQL did not start: ' + call(['docker','logs',name]).stderr)
        time.sleep(3)  # entrypoint's temporary initialization server has stopped
        env = dict(os.environ, SIA_DATABASE_URL=f'postgresql+asyncpg://postgres@/postgres?host={quote(socket)}')
        migration = call([str(API / '.venv/bin/alembic'),'upgrade','014'], cwd=API, env=env)
        assert migration.returncode == 0, migration.stderr
        psql("""INSERT INTO users(id,email,role,created_at,updated_at) VALUES
          ('target','tecemprendelab@gmail.com','Coordinadora',now(),now()),
          ('actor','actor@example.invalid','Coordinadora',now(),now()),
          ('other','other@example.invalid','Gestor',now(),now());
          INSERT INTO entrepreneurships(id,name,created_at,updated_at) VALUES
          ('pulso','Pulso Hídrico',now(),now()),('solera','Solera Biomateriales',now(),now()),
          ('other-project','Other',now(),now());
          INSERT INTO user_role_grants VALUES ('revoked','target','Gestor',now(),now()), ('other-grant','other','Gestor',now(),NULL);
          INSERT INTO entrepreneurship_assignments VALUES ('other-assignment','other-project','other','Gestor',now(),NULL);""")
        count = "SELECT (SELECT count(*) FROM user_role_grants)||','||(SELECT count(*) FROM entrepreneurship_assignments)||','||(SELECT count(*) FROM audit_logs);"
        assert psql(count)[0] == '2,1,0'
        psql(SQL, ok=False, enabled=False)
        psql(SQL, ok=False, database='wrong')
        assert psql(count)[0] == '2,1,0'
        # Deliberate failure after grant insertion proves atomic rollback.
        psql("ALTER TABLE audit_logs ADD CONSTRAINT reject_assignment CHECK (action <> 'manual_project_assignment');")
        _, err = psql(SQL, ok=False)
        assert 'reject_assignment' in err and psql(count)[0] == '2,1,0'
        psql('ALTER TABLE audit_logs DROP CONSTRAINT reject_assignment;')
        for ids in [('other','pulso','solera','actor'),('target','solera','pulso','actor'),('target','pulso','pulso','actor'),('target','pulso','solera','')]:
            psql(SQL, ok=False, ids=ids)
            assert psql(count)[0] == '2,1,0'
        from concurrent.futures import ThreadPoolExecutor
        with ThreadPoolExecutor(max_workers=2) as pool:
            results = list(pool.map(lambda _: psql(SQL), range(2)))
        errors = [x[1] for x in results]
        assert any('inserted grants 2, assignments 4, audits 6' in e for e in errors)
        assert any('inserted grants 0, assignments 0, audits 0' in e for e in errors)
        assert psql(count)[0] == '4,5,6'
        _, err = psql(SQL)
        assert 'inserted grants 0, assignments 0, audits 0' in err
        assert psql(count)[0] == '4,5,6'
        assert psql("SELECT role FROM users WHERE id='target';")[0] == 'Coordinadora'
        assert psql("SELECT count(*) FROM user_role_grants WHERE id='revoked' AND revoked_at IS NOT NULL;")[0] == '1'
        assert psql("SELECT count(*) FROM user_role_grants WHERE id='other-grant' AND user_id='other' AND revoked_at IS NULL;")[0] == '1'
        assert psql("SELECT count(*) FROM entrepreneurship_assignments WHERE id='other-assignment' AND user_id='other' AND revoked_at IS NULL;")[0] == '1'
        assert psql("SELECT count(*) FROM audit_logs WHERE actor_id IS NULL AND \"after\"->>'user_id'='target';")[0] == '6'
        assert psql("SELECT count(*) FROM public.audit_logs WHERE actor_id IS NULL AND \"after\"->>'os_operator'='test-os-operator' AND \"after\"->>'operation'=action;")[0] == '6'
        print('PASS: real migrations 001–014; first run 2 grants/4 assignments/6 audits; rerun zero; identity/project/operator guards; concurrent runs; forced mid-transaction rollback; unrelated and revoked rows preserved')
    finally:
        stop = call(['docker','rm','-f',name])
        if stop.returncode: print('WARNING: container cleanup failed:', stop.stderr)
        shutil.rmtree(socket)

if __name__ == '__main__': main()
