# Phase 4 — Local PostgreSQL and pgvector

## Outcome

The project database is running and healthy at **127.0.0.1:55432**. The approved Phase 3 schema remains the logical contract for the later load. This instance contains the pgvector extension and the database roles, with **zero user tables** at this checkpoint.

| Check | Actual result |
| --- | --- |
| PostgreSQL runtime | **16.16**, Debian build 16.16-1.pgdg13+1 |
| Extension | **vector 1.0.0**, installed in enterprise_knowledge |
| Container and health | enterprise-knowledge-assistant-db-1, running and healthy |
| Persistence configuration | Docker named volume enterprise-knowledge-assistant_pgdata, mounted at /var/lib/postgresql/data |
| Published port | 127.0.0.1:55432 → container port 5432, verified in Docker and on the Windows listener |
| Application connection | Host psql authenticated to enterprise_knowledge as app_user. The default transaction mode was read-only. |
| Vector operation | Euclidean distance from [1,2,3] to [1,2,5] returned **2**. |
| Write permissions | An explicit read-write transaction still received insufficient privilege when app_user tried to create a table in public. The probe transaction rolled back. |
| Authentication | A deliberately incorrect password was rejected. bootstrap_admin authenticated separately with superuser privileges for setup. |
| Existing PostgreSQL | The native service on port 5432 still accepted connections. |
| Phase 3 snapshot | All 4,584 input checksums and seven generated output checksums matched. |

## Local setup and credentials

The registry advertised a Linux x86-64 build for pgvector/pgvector:pg16. Compose pins the platform manifest digest:

    pgvector/pgvector:pg16@sha256:e838cd233b5941791bc946b55c6bfc7daa2eaab344941e33345e734908a940d5

The existing Windows PostgreSQL service occupies port 5432, so the project uses port 55432 on loopback. The container image size reported by Docker was 679,384,520 bytes. The Windows drive had approximately 9.87 GiB free after setup. [Docker port publishing](https://docs.docker.com/engine/network/port-publishing/) · [pgvector](https://github.com/pgvector/pgvector)

The project-local .env contains distinct generated passwords and is ignored by Git. Windows permissions restrict it to the current account, SYSTEM, and local administrators. Compose provides credentials as files under /run/secrets. The container's configured environment contains no plaintext password variables. The bootstrap script uses psql's password command to encrypt the application password before submitting it to the server. [Compose secrets](https://docs.docker.com/reference/compose-file/secrets/) · [psql password command](https://www.postgresql.org/docs/16/app-psql.html)

The setup role owns the project database and creates the extension. The application role receives CONNECT on the project database and USAGE on the public schema. It has no schema creation, temporary-table, or administrative privileges. Future table grants belong to the approved schema and loading phase.

The tested connection string template is:

    postgresql://app_user:REPLACE_WITH_LOCAL_APPLICATION_PASSWORD@127.0.0.1:55432/enterprise_knowledge

The host test supplied the real password through the process environment rather than the command line.

## Commands executed and how to repeat verification

From the project root, the setup used:

    docker desktop status
    docker desktop start --detach
    docker --context desktop-linux info --format '{{.ServerVersion}} {{.OSType}} {{.Architecture}}'
    docker --context desktop-linux pull 'pgvector/pgvector:pg16@sha256:e838cd233b5941791bc946b55c6bfc7daa2eaab344941e33345e734908a940d5'
    docker --context desktop-linux compose config --quiet
    docker --context desktop-linux compose up -d db
    docker --context desktop-linux compose ps
    docker --context desktop-linux compose exec -T db pg_isready -h 127.0.0.1 -U bootstrap_admin -d enterprise_knowledge
    docker --context desktop-linux compose port db 5432

Registry HTTPS requests verified the tag and platform manifest. Scoped Docker inspection checked health, volume, secret file availability, and port binding. PowerShell checks verified the Windows listener and the ignored credential file permissions.

To repeat the host SQL verification, use:

    $entry = [IO.File]::ReadAllLines((Join-Path (Get-Location) '.env')) |
        Where-Object { $_ -match '^APP_DB_PASSWORD=[0-9a-f]{64}$' }
    if (-not $entry) { throw 'The local application password is missing.' }
    $previous = [Environment]::GetEnvironmentVariable('PGPASSWORD','Process')
    try {
        $env:PGPASSWORD = $entry.Substring('APP_DB_PASSWORD='.Length)
        psql -X --no-password --dbname 'postgresql://app_user@127.0.0.1:55432/enterprise_knowledge' --file 'database/verify_phase_4.sql'
        if ($LASTEXITCODE -ne 0) { throw 'Database verification failed.' }
    } finally {
        [Environment]::SetEnvironmentVariable('PGPASSWORD',$previous,'Process')
    }

For a later session, Compose up starts the same service with the named volume. The bootstrap script runs on an empty volume during initialization. Keep the volume to retain the instance. Restart persistence and backup/restore belong to the later acceptance phase.

## Errors and recovery

Docker Desktop initially reported that it could not retrieve status. The local engine was unavailable until Docker Desktop was started. The Linux engine then answered docker info, and the image pull and Compose startup succeeded.

The first registry probe returned HTTP 200 and an index digest, but its response parser did not select a platform digest. A follow-up decoded the registry's binary response as UTF-8 JSON and inspected the platform manifest and its image configuration. It confirmed Linux x86-64 and the digest used in Compose.

## Files and next gate

| File | Purpose |
| --- | --- |
| compose.yaml | Pinned image, local port, named volume, health check, and secret files. |
| database/bootstrap.sh | Creates pgvector and configures the setup and application roles on first startup. |
| database/verify_phase_4.sql | Tests the application login, vector operation, privileges, and empty Phase 4 database. |
| .env.example and .env | Placeholder connection template and the restricted, ignored local credentials. |
| .gitattributes and .gitignore | Preserve LF line endings for the Linux bootstrap and exclude local secrets from Git. |
| docs/PROJECT_STRUCTURE.md | Points to the new database setup and Phase 4 checkpoint. |

The Phase 5 schema migrations and data load require separate approval.
