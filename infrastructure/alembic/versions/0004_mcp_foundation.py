"""First-party MCP registry, workspace policy and scoped read operations."""

from alembic import op

revision = "0004_mcp_foundation"
down_revision = "0003_agent_executions"
branch_labels = None
depends_on = None


def secured(signature: str, definition: str, grant: str) -> None:
    name = signature.split(" RETURNS ", 1)[0]
    op.execute(
        f"CREATE FUNCTION nexus_mcp.{signature} LANGUAGE plpgsql SECURITY DEFINER "
        f"SET search_path=pg_catalog,pg_temp AS $$ {definition} $$"
    )
    op.execute(f"REVOKE ALL ON FUNCTION nexus_mcp.{name} FROM PUBLIC")
    op.execute(f"ALTER FUNCTION nexus_mcp.{name} OWNER TO nexus_mcp_ops")
    op.execute(f"GRANT EXECUTE ON FUNCTION nexus_mcp.{name} TO {grant}")


def upgrade() -> None:
    op.execute("""
      DO $$ BEGIN
        BEGIN CREATE ROLE nexus_mcp_ops NOLOGIN NOINHERIT NOBYPASSRLS;
        EXCEPTION WHEN duplicate_object OR unique_violation THEN NULL; END;
        BEGIN CREATE ROLE nexus_mcp_reader LOGIN NOINHERIT NOBYPASSRLS;
        EXCEPTION WHEN duplicate_object OR unique_violation THEN NULL; END;
        IF EXISTS (SELECT FROM pg_roles WHERE rolname IN ('nexus_mcp_ops','nexus_mcp_reader')
          AND (rolsuper OR rolbypassrls OR rolcreatedb OR rolcreaterole OR rolreplication
            OR rolinherit OR rolcanlogin <> (rolname='nexus_mcp_reader'))) OR EXISTS (
          SELECT FROM pg_auth_members m JOIN pg_roles r ON m.member=r.oid
            WHERE r.rolname IN ('nexus_mcp_ops','nexus_mcp_reader')
        ) THEN RAISE EXCEPTION 'Unexpected MCP role privileges'; END IF;
      END $$;
      CREATE SCHEMA nexus_mcp;
      GRANT USAGE ON SCHEMA nexus_mcp TO nexus_app,nexus_mcp_ops,nexus_mcp_reader,
        nexus_agent_worker;
      GRANT USAGE ON SCHEMA nexus,nexus_agents,nexus_security TO nexus_mcp_ops;
      GRANT EXECUTE ON FUNCTION nexus_security.member_role(uuid,uuid) TO nexus_mcp_ops;
      GRANT SELECT (id,organization_id) ON nexus.workspaces TO nexus_mcp_ops;
      CREATE POLICY mcp_scope ON nexus.workspaces FOR SELECT TO nexus_mcp_ops USING (true);
      GRANT SELECT (id,organization_id,workspace_id,actor_id,worker_id,lease_until,
        state,deadline_at,request_id) ON nexus_agents.runs TO nexus_mcp_ops;
      CREATE POLICY mcp_scope ON nexus_agents.runs FOR SELECT TO nexus_mcp_ops USING (true);

      CREATE TABLE nexus_mcp.servers (
        id text PRIMARY KEY CHECK (id IN ('analytics','database','document','filesystem')),
        available boolean,
        observed_at timestamptz,
        discovered_at timestamptz
      );
      INSERT INTO nexus_mcp.servers (id)
        VALUES ('analytics'),('database'),('document'),('filesystem');
      CREATE TABLE nexus_mcp.tools (
        server text NOT NULL REFERENCES nexus_mcp.servers(id),
        name text NOT NULL CHECK (name ~ '^[a-z][a-z_]{1,63}$'),
        definition jsonb NOT NULL CHECK (octet_length(definition::text)<=18000),
        PRIMARY KEY (server,name)
      );
      CREATE TABLE nexus_mcp.server_policies (
        organization_id uuid NOT NULL,
        workspace_id uuid NOT NULL,
        server text NOT NULL REFERENCES nexus_mcp.servers(id),
        enabled boolean NOT NULL,
        PRIMARY KEY (workspace_id,server),
        FOREIGN KEY (workspace_id,organization_id) REFERENCES nexus.workspaces(id,organization_id)
      );
      GRANT SELECT,INSERT,UPDATE ON nexus_mcp.server_policies TO nexus_app;
      CREATE TABLE nexus_mcp.policies (
        organization_id uuid NOT NULL,
        workspace_id uuid NOT NULL,
        server text NOT NULL,
        tool text NOT NULL,
        enabled boolean NOT NULL,
        fingerprint text NOT NULL CHECK (fingerprint ~ '^[0-9a-f]{64}$'),
        PRIMARY KEY (workspace_id,server,tool),
        FOREIGN KEY (workspace_id,organization_id) REFERENCES nexus.workspaces(id,organization_id),
        FOREIGN KEY (server,tool) REFERENCES nexus_mcp.tools(server,name) ON DELETE CASCADE
      );
      CREATE TABLE nexus_mcp.invocations (
        id uuid PRIMARY KEY,
        organization_id uuid NOT NULL,
        workspace_id uuid NOT NULL,
        actor_id uuid NOT NULL,
        server text NOT NULL REFERENCES nexus_mcp.servers(id),
        tool text NOT NULL CHECK (tool ~ '^[a-z][a-z_]{1,63}$'),
        fingerprint text CHECK (fingerprint ~ '^[0-9a-f]{64}$'),
        execution_id uuid,
        request_id uuid NOT NULL,
        occurred_at timestamptz NOT NULL,
        duration_ms integer NOT NULL CHECK (duration_ms BETWEEN 0 AND 120000),
        category text CHECK (category IN ('denied','invalid_input','unavailable','timeout',
          'protocol','tool','schema_changed','too_large','cancelled','budget')),
        FOREIGN KEY (workspace_id,organization_id) REFERENCES nexus.workspaces(id,organization_id),
        FOREIGN KEY (execution_id,organization_id) REFERENCES nexus_agents.runs(id,organization_id)
      );
      CREATE INDEX mcp_history ON nexus_mcp.invocations
        (organization_id,workspace_id,occurred_at DESC,id DESC);
      CREATE INDEX mcp_execution ON nexus_mcp.invocations (execution_id,occurred_at);
      CREATE TABLE nexus_mcp.documents (
        id uuid PRIMARY KEY,
        organization_id uuid NOT NULL,
        workspace_id uuid NOT NULL,
        filename text NOT NULL CHECK (length(filename) BETWEEN 1 AND 180),
        format text NOT NULL CHECK (format IN ('pdf','docx','txt','csv','xlsx')),
        size_bytes integer NOT NULL CHECK (size_bytes BETWEEN 1 AND 4194304),
        sha256 text NOT NULL CHECK (sha256 ~ '^[0-9a-f]{64}$'),
        created_at timestamptz NOT NULL DEFAULT clock_timestamp(),
        FOREIGN KEY (workspace_id,organization_id) REFERENCES nexus.workspaces(id,organization_id)
      );
      CREATE INDEX mcp_documents ON nexus_mcp.documents (organization_id,workspace_id,created_at);
      CREATE TABLE nexus_mcp.datasets (
        id uuid PRIMARY KEY,
        organization_id uuid NOT NULL,
        workspace_id uuid NOT NULL,
        name text NOT NULL CHECK (length(name) BETWEEN 3 AND 100),
        seed integer NOT NULL,
        created_at timestamptz NOT NULL DEFAULT clock_timestamp(),
        UNIQUE(id,organization_id),
        FOREIGN KEY (workspace_id,organization_id) REFERENCES nexus.workspaces(id,organization_id)
      );
      CREATE INDEX mcp_datasets ON nexus_mcp.datasets (organization_id,workspace_id,created_at);
      CREATE TABLE nexus_mcp.customers (
        dataset_id uuid NOT NULL, organization_id uuid NOT NULL,
        code integer NOT NULL, name text NOT NULL,
        PRIMARY KEY(dataset_id,code),
        FOREIGN KEY(dataset_id,organization_id) REFERENCES nexus_mcp.datasets(id,organization_id)
      );
      CREATE TABLE nexus_mcp.equipment (
        dataset_id uuid NOT NULL, organization_id uuid NOT NULL,
        code integer NOT NULL, category text NOT NULL,
        calendar_days smallint NOT NULL CHECK(calendar_days>0),
        maintenance_days smallint NOT NULL CHECK(maintenance_days BETWEEN 0 AND calendar_days-1),
        maintenance_expense numeric(12,2) NOT NULL CHECK(maintenance_expense>=0),
        supplier text NOT NULL,
        PRIMARY KEY(dataset_id,code),
        FOREIGN KEY(dataset_id,organization_id) REFERENCES nexus_mcp.datasets(id,organization_id)
      );
      CREATE TABLE nexus_mcp.rentals (
        dataset_id uuid NOT NULL, organization_id uuid NOT NULL,
        code integer NOT NULL, customer_code integer NOT NULL, equipment_code integer NOT NULL,
        days smallint NOT NULL CHECK(days>0), late_days smallint NOT NULL CHECK(late_days>=0),
        contract_ref text NOT NULL, PRIMARY KEY(dataset_id,code),
        FOREIGN KEY(dataset_id,organization_id) REFERENCES nexus_mcp.datasets(id,organization_id),
        FOREIGN KEY(dataset_id,customer_code) REFERENCES nexus_mcp.customers(dataset_id,code),
        FOREIGN KEY(dataset_id,equipment_code) REFERENCES nexus_mcp.equipment(dataset_id,code)
      );
      CREATE TABLE nexus_mcp.invoices (
        dataset_id uuid NOT NULL, organization_id uuid NOT NULL,
        code integer NOT NULL, rental_code integer NOT NULL, reference text NOT NULL,
        issued_on date NOT NULL, due_on date NOT NULL CHECK(due_on>=issued_on),
        amount numeric(12,2) NOT NULL CHECK(amount>=0),
        paid numeric(12,2) NOT NULL CHECK(paid BETWEEN 0 AND amount),
        PRIMARY KEY(dataset_id,code),
        FOREIGN KEY(dataset_id,organization_id) REFERENCES nexus_mcp.datasets(id,organization_id),
        FOREIGN KEY(dataset_id,rental_code) REFERENCES nexus_mcp.rentals(dataset_id,code)
      );
      GRANT SELECT,UPDATE ON nexus_mcp.servers TO nexus_app;
      GRANT SELECT,INSERT,UPDATE ON nexus_mcp.tools TO nexus_app;
      GRANT SELECT ON nexus_mcp.tools TO nexus_mcp_ops;
      GRANT SELECT,INSERT,UPDATE ON nexus_mcp.policies TO nexus_app;
      GRANT SELECT,INSERT ON nexus_mcp.invocations TO nexus_app;
      GRANT SELECT ON nexus_mcp.invocations TO nexus_mcp_ops;
      GRANT INSERT ON nexus_mcp.invocations TO nexus_mcp_ops;
    """)
    for table in (
        "server_policies",
        "policies",
        "invocations",
        "documents",
        "datasets",
        "customers",
        "equipment",
        "rentals",
        "invoices",
    ):
        op.execute(f"""
          ALTER TABLE nexus_mcp.{table} ENABLE ROW LEVEL SECURITY;
          ALTER TABLE nexus_mcp.{table} FORCE ROW LEVEL SECURITY;
          CREATE POLICY tenant ON nexus_mcp.{table} TO nexus_app
            USING(organization_id=(SELECT nexus.require_tenant()))
            WITH CHECK(organization_id=(SELECT nexus.require_tenant()));
          CREATE POLICY operations ON nexus_mcp.{table} TO nexus_mcp_ops
            USING (true) WITH CHECK (true);
          GRANT SELECT ON nexus_mcp.{table} TO nexus_mcp_ops;
        """)
        if table not in {"policies", "invocations", "server_policies"}:
            op.execute(f"GRANT SELECT,INSERT ON nexus_mcp.{table} TO nexus_app")

    secured(
        "scope_ok(uuid,uuid,uuid,text,text,uuid,uuid) RETURNS boolean",
        """BEGIN
          RETURN COALESCE(nexus_security.member_role($3,$1)
            IN ('owner','admin','member'),false)
            AND EXISTS (SELECT FROM nexus.workspaces WHERE id=$2 AND organization_id=$1)
            AND NOT EXISTS (SELECT FROM nexus_mcp.server_policies p
              WHERE p.organization_id=$1 AND p.workspace_id=$2 AND p.server=$4 AND NOT p.enabled)
            AND EXISTS (SELECT FROM nexus_mcp.policies p JOIN nexus_mcp.tools t
              ON t.server=p.server AND t.name=p.tool
              WHERE p.organization_id=$1 AND p.workspace_id=$2 AND p.server=$4
              AND p.tool=$5 AND p.enabled AND p.fingerprint=t.definition->>'fingerprint')
            AND (($6 IS NULL AND $7 IS NULL) OR EXISTS (SELECT FROM nexus_agents.runs
              WHERE id=$6 AND worker_id=$7 AND actor_id=$3 AND organization_id=$1
              AND workspace_id=$2 AND state='running' AND lease_until>clock_timestamp()
              AND deadline_at>clock_timestamp()));
        END""",
        "nexus_mcp_reader,nexus_agent_worker",
    )
    secured(
        "worker_tool(uuid,uuid,text,text) RETURNS jsonb",
        """DECLARE result jsonb; BEGIN
          SELECT jsonb_build_object('fingerprint',t.definition->>'fingerprint',
            'request_id',r.request_id) INTO result
          FROM nexus_agents.runs r CROSS JOIN nexus_mcp.tools t
          WHERE r.id=$1 AND r.worker_id=$2 AND t.server=$3 AND t.name=$4
            AND nexus_mcp.scope_ok(r.organization_id,r.workspace_id,r.actor_id,$3,$4,$1,$2);
          RETURN result;
        END""",
        "nexus_agent_worker",
    )
    secured(
        "record_worker(uuid,uuid,uuid,text,text,text,timestamptz,integer,text) RETURNS boolean",
        """BEGIN
          INSERT INTO nexus_mcp.invocations (id,organization_id,workspace_id,actor_id,server,tool,
            fingerprint,execution_id,request_id,occurred_at,duration_ms,category)
          SELECT $3,organization_id,workspace_id,actor_id,$4,$5,$6,id,request_id,$7,$8,$9
          FROM nexus_agents.runs WHERE id=$1 AND worker_id=$2 AND lease_until>clock_timestamp()
            AND state IN ('running','cancellation_requested')
            AND ($4,$5)=('analytics','calculate_numeric_summary');
          RETURN FOUND;
        END""",
        "nexus_agent_worker",
    )
    secured(
        "read_tool(uuid,uuid,uuid,text,text,uuid,uuid,jsonb) RETURNS jsonb",
        """DECLARE answer jsonb; dataset uuid; doc uuid; n int; skip int; BEGIN
          IF NOT nexus_mcp.scope_ok($1,$2,$3,$4,$5,$6,$7)
            THEN RAISE EXCEPTION 'Denied' USING ERRCODE='42501'; END IF;
          n := LEAST(25,GREATEST(1,COALESCE(($8->>'limit')::int,10)));
          skip := LEAST(2000,GREATEST(0,COALESCE(($8->>'offset')::int,0)));
          IF $4 IN ('document','filesystem') THEN
            doc := ($8->>'document_id')::uuid;
            IF $5 IN ('list_documents','list_workspace_files') THEN
              SELECT COALESCE(jsonb_agg(to_jsonb(x)),'[]'::jsonb) INTO answer FROM (
                SELECT id,filename,format,size_bytes,sha256,created_at FROM nexus_mcp.documents
                WHERE organization_id=$1 AND workspace_id=$2 ORDER BY created_at DESC,id
                LIMIT n OFFSET skip
              ) x;
              RETURN jsonb_build_object('documents',answer);
            END IF;
            SELECT to_jsonb(x) INTO answer FROM (
              SELECT id,filename,format,size_bytes,sha256,created_at FROM nexus_mcp.documents
              WHERE organization_id=$1 AND workspace_id=$2 AND id=doc
            ) x;
            RETURN answer;
          END IF;
          IF $4 <> 'database' THEN RETURN NULL; END IF;
          IF $5='list_business_datasets' THEN
            SELECT COALESCE(jsonb_agg(to_jsonb(x)),'[]'::jsonb) INTO answer FROM (
              SELECT id,name,seed,created_at FROM nexus_mcp.datasets
              WHERE organization_id=$1 AND workspace_id=$2 ORDER BY created_at DESC,id
              LIMIT n OFFSET skip
            ) x;
            RETURN jsonb_build_object('datasets',answer);
          END IF;
          dataset := ($8->>'dataset_id')::uuid;
          IF NOT EXISTS (SELECT FROM nexus_mcp.datasets
              WHERE id=dataset AND organization_id=$1 AND workspace_id=$2) THEN RETURN NULL; END IF;
          IF $5='preview_dataset' THEN
            IF $8->>'entity' NOT IN ('customers','equipment','rentals','invoices')
              THEN RETURN NULL; END IF;
            EXECUTE format('SELECT COALESCE(jsonb_agg(to_jsonb(x)-%L-%L),''[]''::jsonb)
              FROM (SELECT * FROM nexus_mcp.%I WHERE dataset_id=$1 AND organization_id=$2
              ORDER BY code LIMIT $3 OFFSET $4) x',
              'dataset_id','organization_id',$8->>'entity')
              INTO answer USING dataset,$1,n,skip;
            RETURN jsonb_build_object('rows',answer,'entity',$8->>'entity');
          ELSIF $5='get_revenue_by_period' THEN
            SELECT COALESCE(jsonb_agg(to_jsonb(x)),'[]'::jsonb) INTO answer FROM (
              SELECT to_char(issued_on,'YYYY-MM') AS period,count(*) AS invoice_count,
                sum(amount)::text AS invoiced FROM nexus_mcp.invoices
              WHERE dataset_id=dataset AND organization_id=$1
                AND issued_on BETWEEN ($8->>'start')::date AND ($8->>'end')::date
              GROUP BY 1 ORDER BY 1 LIMIT n OFFSET skip
            ) x;
            RETURN jsonb_build_object('periods',answer,'currency','USD',
              'definition','Sum of invoice face amounts by issue month.');
          ELSIF $5='get_equipment_utilization' THEN
            SELECT COALESCE(jsonb_agg(to_jsonb(x)),'[]'::jsonb) INTO answer FROM (
              SELECT e.code,e.category,e.calendar_days-e.maintenance_days AS available_days,
                COALESCE(sum(r.days),0) AS rented_days,
                round(100.0*COALESCE(sum(r.days),0)/(e.calendar_days-e.maintenance_days),2)
                  ::text AS utilization_percent
              FROM nexus_mcp.equipment e LEFT JOIN nexus_mcp.rentals r
                ON e.dataset_id=r.dataset_id AND e.code=r.equipment_code
              WHERE e.dataset_id=dataset AND e.organization_id=$1
              GROUP BY e.dataset_id,e.code ORDER BY e.code LIMIT n OFFSET skip
            ) x;
            RETURN jsonb_build_object('equipment',answer,
              'definition','Rented days divided by calendar days less maintenance days.');
          ELSIF $5='get_overdue_invoices' THEN
            SELECT COALESCE(jsonb_agg(to_jsonb(x)),'[]'::jsonb) INTO answer FROM (
              SELECT code,reference,due_on,(amount-paid)::text AS balance,
                ($8->>'as_of')::date-due_on AS days_overdue FROM nexus_mcp.invoices
              WHERE dataset_id=dataset AND organization_id=$1
                AND amount>paid AND due_on<($8->>'as_of')::date
              ORDER BY due_on,code LIMIT n OFFSET skip
            ) x;
            RETURN jsonb_build_object('invoices',answer,'currency','USD','as_of',$8->>'as_of');
          END IF;
          RETURN NULL;
        END""",
        "nexus_mcp_reader",
    )


def downgrade() -> None:
    op.execute("""
      DROP POLICY mcp_scope ON nexus.workspaces;
      DROP POLICY mcp_scope ON nexus_agents.runs;
      REVOKE SELECT (id,organization_id) ON nexus.workspaces FROM nexus_mcp_ops;
      REVOKE SELECT (id,organization_id,workspace_id,actor_id,worker_id,lease_until,
        state,deadline_at,request_id) ON nexus_agents.runs FROM nexus_mcp_ops;
      REVOKE EXECUTE ON FUNCTION nexus_security.member_role(uuid,uuid) FROM nexus_mcp_ops;
      REVOKE USAGE ON SCHEMA nexus,nexus_agents,nexus_security FROM nexus_mcp_ops;
      DROP SCHEMA nexus_mcp CASCADE;
    """)
