\set ON_ERROR_STOP on

SELECT current_database() AS database_name, current_user AS login_role,
       current_setting('server_version') AS postgresql_version,
       current_setting('transaction_read_only') AS read_only;
SELECT extname, extversion FROM pg_extension WHERE extname = 'vector';
SELECT '[1,2,3]'::vector <-> '[1,2,5]'::vector AS euclidean_distance;

DO $check$
BEGIN
    IF current_user <> 'app_user' OR current_database() <> 'enterprise_knowledge'
       OR current_setting('transaction_read_only') <> 'on' THEN
        RAISE EXCEPTION 'Unexpected database, application role, or transaction setting';
    END IF;
    IF ('[1,2,3]'::vector <-> '[1,2,5]'::vector) IS DISTINCT FROM 2::double precision THEN
        RAISE EXCEPTION 'Unexpected vector distance';
    END IF;
    IF has_database_privilege(current_database(), 'CREATE')
       OR has_database_privilege(current_database(), 'TEMPORARY')
       OR has_database_privilege('postgres', 'CONNECT')
       OR has_schema_privilege('public', 'CREATE')
       OR EXISTS (SELECT FROM pg_roles WHERE rolname = current_user
                  AND (rolsuper OR rolcreatedb OR rolcreaterole OR rolreplication OR rolbypassrls)) THEN
        RAISE EXCEPTION 'Application role has unexpected privileges';
    END IF;
    IF EXISTS (SELECT FROM pg_class AS c JOIN pg_namespace AS n ON n.oid = c.relnamespace
               WHERE c.relkind IN ('r', 'p', 'f') AND n.nspname <> 'information_schema'
                 AND n.nspname !~ '^pg_') THEN
        RAISE EXCEPTION 'User tables are already present in the Phase 4 database';
    END IF;
END
$check$;

BEGIN READ WRITE;
DO $probe$
BEGIN
    BEGIN
        EXECUTE 'CREATE TABLE public.phase_4_write_probe (id integer)';
        RAISE EXCEPTION 'Application role unexpectedly created a table';
    EXCEPTION WHEN insufficient_privilege THEN
        RAISE NOTICE 'Application CREATE TABLE was denied by schema permissions';
    END;
END
$probe$;
ROLLBACK;
