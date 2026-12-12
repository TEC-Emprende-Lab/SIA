-- BORRADOR INHABILITADO POR DEFECTO; no ejecutarlo en producción.
-- La habilitación y los valores suministrados NO autentican servidor ni operador.
-- Requiere comprobación independiente del destino, autorización y revisión previa.
-- Parámetros psql: allow_manual_014=true, expected_database, target_id, target_email,
-- pulso_id, solera_id, os_operator. El operador es una declaración no autenticada.
-- Solo serializa ejecuciones cooperantes mediante advisory lock; otros escritores
-- pueden causar conflictos, rollback o cambios posteriores. Releer estado efectivo.
\set ON_ERROR_STOP on
\if :{?allow_manual_014}
\else
  \set allow_manual_014 false
\endif
\if :allow_manual_014
\else
  DO $$ BEGIN RAISE EXCEPTION 'borrador inhabilitado por defecto'; END $$;
\endif
BEGIN;
SELECT set_config('sia_manual.database', :'expected_database', true),
       set_config('sia_manual.target_id', :'target_id', true),
       set_config('sia_manual.target_email', :'target_email', true),
       set_config('sia_manual.pulso_id', :'pulso_id', true),
       set_config('sia_manual.solera_id', :'solera_id', true),
       set_config('sia_manual.os_operator', :'os_operator', true);
DO $$
DECLARE
 u text := current_setting('sia_manual.target_id');
 v_email text := current_setting('sia_manual.target_email');
 p text := current_setting('sia_manual.pulso_id');
 s text := current_setting('sia_manual.solera_id');
 operator_name text := current_setting('sia_manual.os_operator');
 expected_db text := current_setting('sia_manual.database');
 r text; project text; new_id text; n integer;
 inserted_grants integer := 0; inserted_assignments integer := 0;
BEGIN
 IF expected_db = '' OR current_database() <> expected_db THEN
   RAISE EXCEPTION 'database mismatch';
 END IF;
 IF u = '' OR v_email <> 'tecemprendelab@gmail.com' OR p = '' OR s = '' OR btrim(operator_name) = '' OR p = s THEN
   RAISE EXCEPTION 'invalid parameters';
 END IF;
 -- All copies of this script must take this same transaction-scoped lock.
 PERFORM pg_catalog.pg_advisory_xact_lock(pg_catalog.hashtextextended('sia_manual_014:' || u, 0));
 IF (SELECT count(*) FROM public.alembic_version) <> 1 OR
    (SELECT count(*) FROM public.alembic_version WHERE version_num='014') <> 1 THEN
   RAISE EXCEPTION 'schema revision must be exactly 014';
 END IF;
 PERFORM 1 FROM public.users WHERE id=u FOR UPDATE;
 PERFORM 1 FROM public.entrepreneurships WHERE id IN (p,s) ORDER BY id FOR SHARE;
 IF (SELECT count(*) FROM public.users WHERE id=u AND email=v_email AND role='Coordinadora') <> 1
    OR (SELECT count(*) FROM public.users AS usr WHERE usr.email=v_email) <> 1 THEN
   RAISE EXCEPTION 'target identity mismatch';
 END IF;
 IF (SELECT count(*) FROM public.entrepreneurships WHERE id=p AND name='Pulso Hídrico') <> 1
 OR (SELECT count(*) FROM public.entrepreneurships WHERE id=s AND name='Solera Biomateriales') <> 1
 OR (SELECT count(*) FROM public.entrepreneurships WHERE name='Pulso Hídrico') <> 1
 OR (SELECT count(*) FROM public.entrepreneurships WHERE name='Solera Biomateriales') <> 1 THEN
   RAISE EXCEPTION 'project identity mismatch or ambiguous name';
 END IF;
 FOREACH r IN ARRAY ARRAY['Gestor','Emprendedor'] LOOP
   SELECT count(*) INTO n FROM public.user_role_grants WHERE user_id=u AND role=r AND revoked_at IS NULL;
   IF n > 1 THEN RAISE EXCEPTION 'duplicate active grant'; END IF;
   IF n=0 THEN
     new_id := gen_random_uuid()::text;
     INSERT INTO public.user_role_grants(id,user_id,role,created_at) VALUES(new_id,u,r,now());
     INSERT INTO public.audit_logs(id,actor_id,action,entity_type,entity_id,"before","after",created_at)
       VALUES(gen_random_uuid()::text,NULL,'manual_role_grant','user_role_grant',new_id,NULL,
              json_build_object('user_id',u,'role',r,'source','manual_014','os_operator',operator_name,'operation','manual_role_grant'),now());
     inserted_grants := inserted_grants + 1;
   END IF;
   FOREACH project IN ARRAY ARRAY[p,s] LOOP
     SELECT count(*) INTO n FROM public.entrepreneurship_assignments WHERE user_id=u AND entrepreneurship_id=project AND role=r AND revoked_at IS NULL;
     IF n > 1 THEN RAISE EXCEPTION 'duplicate active assignment'; END IF;
     IF n=0 THEN
       new_id := gen_random_uuid()::text;
       INSERT INTO public.entrepreneurship_assignments(id,entrepreneurship_id,user_id,role,created_at) VALUES(new_id,project,u,r,now());
       INSERT INTO public.audit_logs(id,actor_id,action,entity_type,entity_id,"before","after",created_at)
         VALUES(gen_random_uuid()::text,NULL,'manual_project_assignment','entrepreneurship_assignment',new_id,NULL,
                json_build_object('user_id',u,'role',r,'entrepreneurship_id',project,'source','manual_014','os_operator',operator_name,'operation','manual_project_assignment'),now());
       inserted_assignments := inserted_assignments + 1;
     END IF;
   END LOOP;
 END LOOP;
 IF (SELECT count(*) FROM public.user_role_grants WHERE user_id=u AND role IN ('Gestor','Emprendedor') AND revoked_at IS NULL) <> 2
 OR (SELECT count(*) FROM public.entrepreneurship_assignments WHERE user_id=u AND entrepreneurship_id IN (p,s) AND role IN ('Gestor','Emprendedor') AND revoked_at IS NULL) <> 4
 THEN RAISE EXCEPTION 'postcondition mismatch'; END IF;
 RAISE NOTICE 'inserted grants %, assignments %, audits %', inserted_grants, inserted_assignments, inserted_grants + inserted_assignments;
END $$;
COMMIT;
