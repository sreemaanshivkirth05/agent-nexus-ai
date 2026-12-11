\getenv runtime_password NEXUS_RUNTIME_PASSWORD
SELECT length(:'runtime_password') > 0 AS runtime_password_set \gset
\if :runtime_password_set
BEGIN;
SET LOCAL log_min_error_statement = PANIC;
CREATE ROLE nexus_app LOGIN INHERIT NOSUPERUSER NOCREATEDB NOCREATEROLE
    NOREPLICATION NOBYPASSRLS PASSWORD :'runtime_password';
COMMIT;
\else
DO $$ BEGIN RAISE EXCEPTION 'Configure the runtime password before initdb'; END $$;
\endif
