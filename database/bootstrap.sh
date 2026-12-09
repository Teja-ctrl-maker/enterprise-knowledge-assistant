#!/bin/sh

(
    set -eu
    psql -X --no-password -v ON_ERROR_STOP=1 --username "$POSTGRES_USER" --dbname "$POSTGRES_DB" <<'SQL'
BEGIN;
CREATE EXTENSION IF NOT EXISTS vector;
SELECT 'CREATE ROLE app_user LOGIN NOSUPERUSER NOCREATEDB NOCREATEROLE NOREPLICATION NOBYPASSRLS'
WHERE NOT EXISTS (SELECT FROM pg_roles WHERE rolname = 'app_user')
\gexec
REVOKE ALL ON DATABASE enterprise_knowledge FROM PUBLIC;
REVOKE CONNECT ON DATABASE postgres, template1 FROM PUBLIC;
REVOKE CREATE ON SCHEMA public FROM PUBLIC;
GRANT CONNECT ON DATABASE enterprise_knowledge TO app_user;
GRANT USAGE ON SCHEMA public TO app_user;
ALTER ROLE app_user IN DATABASE enterprise_knowledge SET default_transaction_read_only = on;
COMMIT;
SQL

    # psql encrypts the password before sending it to PostgreSQL.
    app_password=$(cat /run/secrets/postgres_app_password)
    test -n "$app_password"
    printf '%s\n%s\n' "$app_password" "$app_password" |
        psql -X --no-password -v ON_ERROR_STOP=1 --username "$POSTGRES_USER" --dbname "$POSTGRES_DB" \
            --command='\password app_user'
)
