"""Durable agent execution queue and restricted worker leases."""

from alembic import op

revision = "0003_agent_executions"
down_revision = "0002_authentication"
branch_labels = None
depends_on = None


def function(signature: str, body: str, grantee: str = "nexus_agent_worker") -> None:
    name = signature.split(" RETURNS ", 1)[0]
    op.execute(
        f"CREATE FUNCTION nexus_agents.{signature} LANGUAGE plpgsql SECURITY DEFINER "
        f"SET search_path = pg_catalog, pg_temp AS $$ {body} $$"
    )
    op.execute(f"REVOKE ALL ON FUNCTION nexus_agents.{name} FROM PUBLIC")
    op.execute(f"GRANT EXECUTE ON FUNCTION nexus_agents.{name} TO {grantee}")
    op.execute(f"ALTER FUNCTION nexus_agents.{name} OWNER TO nexus_agent_ops")


def upgrade() -> None:
    op.execute("""
        DO $$ BEGIN
            BEGIN
                CREATE ROLE nexus_agent_ops NOLOGIN NOINHERIT NOSUPERUSER NOBYPASSRLS
                    NOCREATEDB NOCREATEROLE NOREPLICATION;
            EXCEPTION WHEN duplicate_object OR unique_violation THEN NULL;
            END;
            BEGIN
                CREATE ROLE nexus_agent_worker LOGIN NOINHERIT NOSUPERUSER NOBYPASSRLS
                    NOCREATEDB NOCREATEROLE NOREPLICATION;
            EXCEPTION WHEN duplicate_object OR unique_violation THEN NULL;
            END;
            IF EXISTS (
                SELECT FROM pg_catalog.pg_roles WHERE rolname IN
                    ('nexus_agent_ops','nexus_agent_worker')
                AND (rolsuper OR rolbypassrls OR rolcreatedb OR rolcreaterole OR rolreplication
                     OR rolinherit OR rolcanlogin <> (rolname = 'nexus_agent_worker'))
            ) OR EXISTS (
                SELECT FROM pg_catalog.pg_auth_members m JOIN pg_catalog.pg_roles r
                    ON m.member = r.oid WHERE r.rolname IN ('nexus_agent_ops','nexus_agent_worker')
            ) THEN RAISE EXCEPTION 'Unexpected agent role privileges';
            END IF;
        END $$;
        CREATE SCHEMA nexus_agents;
        GRANT USAGE ON SCHEMA nexus_agents TO nexus_app, nexus_agent_worker, nexus_agent_ops;
        ALTER TABLE nexus.workspaces ADD CONSTRAINT uq_workspaces_id_org UNIQUE(id,organization_id);
        CREATE TABLE nexus_agents.runs (
            id uuid PRIMARY KEY,
            organization_id uuid NOT NULL REFERENCES nexus.organizations(id),
            workspace_id uuid NOT NULL,
            actor_id uuid NOT NULL REFERENCES nexus.user_identities(id),
            idempotency_key uuid NOT NULL,
            request_id uuid NOT NULL,
            objective text NOT NULL CHECK (length(objective) BETWEEN 3 AND 2000),
            provider text NOT NULL CHECK (provider IN ('deterministic','ollama')),
            state text NOT NULL DEFAULT 'queued' CHECK (state IN (
                'queued','running','waiting_for_clarification','cancellation_requested',
                'cancelled','completed','partially_completed','failed'
            )),
            payload jsonb NOT NULL CHECK (octet_length(payload::text) <= 12000),
            result jsonb CHECK (octet_length(result::text) <= 36000),
            clarification jsonb CHECK (octet_length(clarification::text) <= 4000),
            clarification_count integer NOT NULL DEFAULT 0 CHECK (clarification_count IN (0,1)),
            attempt integer NOT NULL DEFAULT 0 CHECK (attempt BETWEEN 0 AND 4),
            worker_id uuid,
            lease_until timestamptz,
            deadline_at timestamptz NOT NULL DEFAULT (clock_timestamp() + interval '120 seconds'),
            created_at timestamptz NOT NULL DEFAULT clock_timestamp(),
            updated_at timestamptz NOT NULL DEFAULT clock_timestamp(),
            started_at timestamptz,
            finished_at timestamptz,
            UNIQUE (id, organization_id),
            FOREIGN KEY (workspace_id, organization_id)
                REFERENCES nexus.workspaces(id, organization_id),
            UNIQUE (organization_id, workspace_id, actor_id, idempotency_key)
        );
        CREATE INDEX agent_runs_history ON nexus_agents.runs
            (organization_id, workspace_id, created_at DESC, id DESC);
        CREATE INDEX agent_runs_active ON nexus_agents.runs (actor_id, organization_id, state)
            WHERE finished_at IS NULL;
        CREATE INDEX agent_runs_claim ON nexus_agents.runs (provider, state, created_at)
            WHERE finished_at IS NULL;
        CREATE TABLE nexus_agents.events (
            id bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
            execution_id uuid NOT NULL,
            organization_id uuid NOT NULL,
            occurred_at timestamptz NOT NULL DEFAULT clock_timestamp(),
            payload jsonb NOT NULL CHECK (octet_length(payload::text) <= 800),
            FOREIGN KEY (execution_id, organization_id)
                REFERENCES nexus_agents.runs (id, organization_id)
        );
        CREATE INDEX agent_events_replay ON nexus_agents.events (execution_id, id);
        CREATE TABLE nexus_agents.heartbeat (
            singleton boolean PRIMARY KEY DEFAULT true CHECK (singleton),
            provider text NOT NULL CHECK (provider IN ('deterministic','ollama','unavailable')),
            model_name text CHECK (length(model_name) <= 120),
            model_available boolean NOT NULL,
            checked_at timestamptz NOT NULL
        );
        ALTER TABLE nexus_agents.runs ENABLE ROW LEVEL SECURITY;
        ALTER TABLE nexus_agents.runs FORCE ROW LEVEL SECURITY;
        ALTER TABLE nexus_agents.events ENABLE ROW LEVEL SECURITY;
        ALTER TABLE nexus_agents.events FORCE ROW LEVEL SECURITY;
        CREATE POLICY tenant_runs ON nexus_agents.runs TO nexus_app
            USING (organization_id = (SELECT nexus.require_tenant()))
            WITH CHECK (organization_id = (SELECT nexus.require_tenant()));
        CREATE POLICY tenant_events ON nexus_agents.events TO nexus_app
            USING (organization_id = (SELECT nexus.require_tenant()))
            WITH CHECK (organization_id = (SELECT nexus.require_tenant()));
        CREATE POLICY agent_operations ON nexus_agents.runs TO nexus_agent_ops
            USING (true) WITH CHECK (true);
        CREATE POLICY agent_operations ON nexus_agents.events TO nexus_agent_ops
            USING (true) WITH CHECK (true);
        GRANT SELECT, INSERT, UPDATE ON nexus_agents.runs TO nexus_app, nexus_agent_ops;
        GRANT SELECT, INSERT ON nexus_agents.events TO nexus_app, nexus_agent_ops;
        GRANT SELECT ON nexus_agents.heartbeat TO nexus_app;
        GRANT SELECT, INSERT, UPDATE ON nexus_agents.heartbeat TO nexus_agent_ops;
        GRANT USAGE ON SCHEMA nexus_security TO nexus_agent_ops;
        GRANT EXECUTE ON FUNCTION nexus_security.member_role(uuid,uuid) TO nexus_agent_ops;
        GRANT INSERT ON nexus_security.audit_events TO nexus_agent_ops;
        CREATE POLICY agent_audit_append ON nexus_security.audit_events
            FOR INSERT TO nexus_agent_ops WITH CHECK (event_type IN
                ('execution.completed','execution.failed','execution.cancelled',
                'execution.partially_completed') AND metadata = '{}'::jsonb);
    """)
    function(
        "heartbeat(text, text, boolean) RETURNS void",
        """BEGIN
            INSERT INTO nexus_agents.heartbeat (provider,model_name,model_available,checked_at)
            VALUES ($1,$2,$3,clock_timestamp()) ON CONFLICT (singleton) DO UPDATE SET
                provider=EXCLUDED.provider, model_name=EXCLUDED.model_name,
                model_available=EXCLUDED.model_available, checked_at=EXCLUDED.checked_at;
        END""",
    )
    function(
        "active_for(uuid) RETURNS bigint",
        """BEGIN RETURN (SELECT count(*) FROM nexus_agents.runs
            WHERE actor_id=$1 AND finished_at IS NULL AND deadline_at>clock_timestamp()); END""",
        grantee="nexus_app",
    )
    function(
        "claim(uuid, text) RETURNS jsonb",
        """DECLARE picked nexus_agents.runs; expired nexus_agents.runs; BEGIN
          FOR expired IN SELECT * FROM nexus_agents.runs WHERE finished_at IS NULL
              AND (lease_until IS NULL OR lease_until <= clock_timestamp())
              AND (deadline_at <= clock_timestamp() OR state='cancellation_requested'
                   OR nexus_security.member_role(actor_id,organization_id)
                        NOT IN ('owner','admin','member')
                   OR nexus_security.member_role(actor_id,organization_id) IS NULL
                   OR (state='running' AND attempt >= 2))
              ORDER BY deadline_at LIMIT 32 FOR UPDATE SKIP LOCKED
          LOOP
            UPDATE nexus_agents.runs SET
                state=CASE WHEN expired.state='cancellation_requested' THEN 'cancelled'
                           ELSE 'failed' END,
                finished_at=clock_timestamp(), updated_at=clock_timestamp(),
                worker_id=NULL, lease_until=NULL WHERE id=expired.id;
            INSERT INTO nexus_agents.events(execution_id,organization_id,payload)
              VALUES(expired.id,expired.organization_id,jsonb_build_object('kind','finished',
                'summary',CASE WHEN expired.state='cancellation_requested'
                    THEN 'Cancellation acknowledged after worker recovery.'
                    ELSE 'Execution expired, lost authorization, or exhausted recovery.' END));
            INSERT INTO nexus_security.audit_events
              (id,event_type,actor_id,organization_id,target_id,request_id,outcome)
              VALUES(gen_random_uuid(),CASE WHEN expired.state='cancellation_requested'
                     THEN 'execution.cancelled' ELSE 'execution.failed' END,
                     expired.actor_id,expired.organization_id,expired.id,
                     expired.request_id,'success');
          END LOOP;
          SELECT * INTO picked FROM nexus_agents.runs WHERE provider=$2
            AND (state='queued' OR (state='running' AND lease_until<=clock_timestamp()
                 AND attempt < 2))
            AND deadline_at>clock_timestamp()
            AND nexus_security.member_role(actor_id,organization_id) IN ('owner','admin','member')
            ORDER BY created_at,id LIMIT 1 FOR UPDATE SKIP LOCKED;
          IF NOT FOUND THEN RETURN NULL; END IF;
          UPDATE nexus_agents.runs SET state='running', attempt=attempt+1,
              worker_id=$1, lease_until=clock_timestamp()+interval '12 seconds',
              started_at=coalesce(started_at,clock_timestamp()), updated_at=clock_timestamp()
              WHERE id=picked.id RETURNING * INTO picked;
          INSERT INTO nexus_agents.events(execution_id,organization_id,payload)
            VALUES(picked.id,picked.organization_id,jsonb_build_object('kind','started','summary',
              CASE WHEN picked.attempt>1 THEN 'Worker started a new bounded attempt.'
              ELSE 'Worker claimed the execution.' END));
          RETURN jsonb_build_object('id',picked.id,'attempt',picked.attempt,
              'payload',picked.payload,'clarification',picked.clarification,
              'remaining',extract(epoch FROM picked.deadline_at-clock_timestamp()));
        END""",
    )
    function(
        "pulse(uuid, uuid, integer) RETURNS text",
        """DECLARE current_state text; BEGIN
          UPDATE nexus_agents.runs SET lease_until=clock_timestamp()+interval '12 seconds'
          WHERE id=$1 AND worker_id=$2 AND attempt=$3 AND lease_until>clock_timestamp()
            AND deadline_at>clock_timestamp() AND state IN ('running','cancellation_requested')
          RETURNING state INTO current_state;
          RETURN current_state;
        END""",
    )
    function(
        "event(uuid, uuid, integer, jsonb) RETURNS boolean",
        """DECLARE tenant uuid; BEGIN
          SELECT organization_id INTO tenant FROM nexus_agents.runs WHERE id=$1
            AND worker_id=$2 AND attempt=$3 AND lease_until>clock_timestamp()
            AND state='running' FOR UPDATE;
          IF NOT FOUND THEN RETURN false; END IF;
          INSERT INTO nexus_agents.events(execution_id,organization_id,payload)
            VALUES($1,tenant,$4);
          RETURN true;
        END""",
    )
    function(
        "finish(uuid, uuid, integer, text, jsonb) RETURNS text",
        """DECLARE finished nexus_agents.runs; BEGIN
          IF $4 NOT IN ('completed','partially_completed','failed','waiting_for_clarification',
                       'cancelled') THEN RAISE EXCEPTION 'Invalid agent status'; END IF;
          UPDATE nexus_agents.runs SET
            state=CASE WHEN state='cancellation_requested' THEN 'cancelled'
                       WHEN $4='waiting_for_clarification' AND clarification_count>0
                       THEN 'partially_completed' ELSE $4 END,
            result=$5, worker_id=NULL, lease_until=NULL, updated_at=clock_timestamp(),
            deadline_at=CASE WHEN $4='waiting_for_clarification'
                             THEN clock_timestamp()+interval '10 minutes' ELSE deadline_at END,
            finished_at=CASE WHEN $4='waiting_for_clarification' AND state='running'
                              AND clarification_count=0 THEN NULL ELSE clock_timestamp() END
            WHERE id=$1 AND worker_id=$2 AND attempt=$3 AND lease_until>clock_timestamp()
              AND state IN ('running','cancellation_requested') RETURNING * INTO finished;
          IF NOT FOUND THEN RETURN NULL; END IF;
          INSERT INTO nexus_agents.events(execution_id,organization_id,payload)
          VALUES($1,finished.organization_id,jsonb_build_object('kind',
            CASE WHEN finished.finished_at IS NULL
                 THEN 'clarification_required' ELSE 'finished' END,
            'summary',CASE WHEN finished.finished_at IS NULL THEN 'Waiting for clarification.'
                           ELSE 'Execution ended with status: '||finished.state END));
          IF finished.finished_at IS NOT NULL THEN
            INSERT INTO nexus_security.audit_events
              (id,event_type,actor_id,organization_id,target_id,request_id,outcome)
              VALUES(gen_random_uuid(),'execution.'||finished.state,finished.actor_id,
                     finished.organization_id,$1,finished.request_id,'success');
          END IF;
          RETURN finished.state;
        END""",
    )


def downgrade() -> None:
    op.execute("""
        DROP POLICY agent_audit_append ON nexus_security.audit_events;
        REVOKE INSERT ON nexus_security.audit_events FROM nexus_agent_ops;
        REVOKE EXECUTE ON FUNCTION nexus_security.member_role(uuid,uuid) FROM nexus_agent_ops;
        REVOKE USAGE ON SCHEMA nexus_security FROM nexus_agent_ops;
        DROP SCHEMA nexus_agents CASCADE;
        ALTER TABLE nexus.workspaces DROP CONSTRAINT uq_workspaces_id_org;
    """)
