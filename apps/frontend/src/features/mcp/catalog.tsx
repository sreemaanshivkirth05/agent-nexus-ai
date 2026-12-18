"use client";

import { useMutation, useQueryClient } from "@tanstack/react-query";
import { useState, type FormEvent } from "react";
import { z } from "zod";
import { useSession } from "@/components/providers";
import { Button } from "@/components/ui/button";
import { Badge, Empty, ErrorNotice } from "@/components/ui/feedback";
import { Field, Input, Select } from "@/components/ui/fields";
import { tenantKey } from "@/lib/permissions";
import { dateTime } from "@/lib/utils";
import { Json, Output, panel, useInvoke } from "./common";
import {
  type Catalog,
  type Location,
  type Server,
  type Tool,
  apiBase,
  formArguments,
  label,
  schemaFields,
  serverSchema,
  toolSchema,
} from "./contracts";

export function Marketplace({ location, data }: { location: Location; data: Catalog }) {
  const { session } = useSession();
  const client = useQueryClient();
  const serverPolicy = useMutation({
    mutationFn: async (server: Server) =>
      session.call(`${apiBase(location)}/servers/${server.id}`, serverSchema, {
        method: "PATCH",
        body: { enabled: !server.enabled },
      }),
    onSuccess: () =>
      client.invalidateQueries({ queryKey: tenantKey(location.org, "mcp", location.workspace) }),
  });
  const refresh = useMutation({
    mutationFn: async (server: Server) =>
      session.call(`${apiBase(location)}/servers/${server.id}/refresh`, serverSchema, {
        method: "POST",
      }),
    onSuccess: async () => {
      await client.invalidateQueries({
        queryKey: tenantKey(location.org, "mcp", location.workspace),
      });
      await client.invalidateQueries({ queryKey: ["system", "mcp-health"] });
    },
  });
  return (
    <>
      {refresh.isError && <ErrorNotice error={refresh.error} />}
      {serverPolicy.isError && <ErrorNotice error={serverPolicy.error} />}
      <div className="grid gap-4 lg:grid-cols-2">
        {data.servers.map((server) => (
          <section key={server.id} className={panel}>
            <div className="flex flex-wrap justify-between gap-2">
              <h2 className="font-semibold">{server.name}</h2>
              <Badge tone={server.status === "available" ? "success" : "neutral"}>
                {label(server.status)}
              </Badge>
            </div>
            <p className="text-sm text-muted">{server.description}</p>
            <dl className="grid gap-1 text-sm">
              <div>
                <dt className="inline text-muted">Transport </dt>
                <dd className="inline">Streamable HTTP</dd>
              </div>
              <div>
                <dt className="inline text-muted">Protocol </dt>
                <dd className="inline">{server.protocol}</dd>
              </div>
              <div>
                <dt className="inline text-muted">Observed </dt>
                <dd className="inline">
                  {server.observed_at ? dateTime(server.observed_at) : "Awaiting discovery"}
                </dd>
              </div>
              <div>
                <dt className="inline text-muted">Last discovery </dt>
                <dd className="inline">
                  {server.discovered_at ? dateTime(server.discovered_at) : "Awaiting discovery"}
                </dd>
              </div>
            </dl>
            <p className="text-sm">
              {server.tools.length} discovered ·{" "}
              {server.tools.filter((tool) => tool.enabled).length} enabled
            </p>
            {data.can_manage && (
              <div className="flex flex-wrap gap-2">
                <Button
                  variant="secondary"
                  onClick={() => serverPolicy.mutate(server)}
                  disabled={serverPolicy.isPending}
                  aria-label={`${server.enabled ? "Disable" : "Enable"} ${server.name}`}
                >
                  {server.enabled ? "Disable server" : "Enable server"}
                </Button>
                <Button
                  variant="secondary"
                  className="w-fit"
                  onClick={() => refresh.mutate(server)}
                  disabled={refresh.isPending}
                  aria-label={`Discover ${server.name}`}
                >
                  {refresh.isPending && refresh.variables?.id === server.id
                    ? "Discovering…"
                    : "Discover tools"}
                </Button>
              </div>
            )}
          </section>
        ))}
      </div>
      <section className={panel}>
        <h2 className="font-semibold">Planned servers</h2>
        <ul className="grid gap-2 sm:grid-cols-2">
          {data.planned.map((name) => (
            <li key={name} className="flex items-center gap-3">
              <Badge>Planned</Badge>
              {name}
            </li>
          ))}
        </ul>
      </section>
    </>
  );
}

export function Registry({ location, data }: { location: Location; data: Catalog }) {
  const { session } = useSession();
  const client = useQueryClient();
  const permission = useMutation({
    mutationFn: async ({ server, tool }: { server: Server; tool: Tool }) =>
      session.call(`${apiBase(location)}/servers/${server.id}/tools/${tool.name}`, toolSchema, {
        method: "PATCH",
        body: { enabled: !tool.enabled },
      }),
    onSuccess: () =>
      client.invalidateQueries({ queryKey: tenantKey(location.org, "mcp", location.workspace) }),
  });
  const [selected, setSelected] = useState("");
  const groups = data.servers.filter(
    (server) => (!selected || server.id === selected) && server.tools.length,
  );
  if (!data.servers.some((server) => server.tools.length))
    return (
      <Empty
        title="No discovered tools"
        detail="An administrator can discover the approved servers from MCP Marketplace."
      />
    );
  return (
    <>
      <Field id="registry-server" label="Server">
        <Select
          id="registry-server"
          value={selected}
          onChange={(event) => setSelected(event.target.value)}
        >
          <option value="">All servers</option>
          {data.servers.map((server) => (
            <option key={server.id} value={server.id}>
              {server.name}
            </option>
          ))}
        </Select>
      </Field>
      {permission.isError && <ErrorNotice error={permission.error} />}
      {groups.map((server) => (
        <section key={server.id} className={panel}>
          <h2 className="font-semibold">{server.name}</h2>
          {server.tools.map((tool) => (
            <article key={tool.name} className="grid gap-2 border-t border-line pt-3">
              <div className="flex flex-wrap items-center gap-2">
                <h3 className="font-medium">{tool.name}</h3>
                <Badge>{label(tool.risk)}</Badge>
                <Badge>{tool.enabled ? "Enabled" : "Disabled"}</Badge>
                <Badge>{label(server.status)}</Badge>
              </div>
              <p className="text-sm text-muted">{tool.description}</p>
              <p className="text-xs text-muted">
                Invocation requires member, admin, or owner access and workspace enablement.
              </p>
              <details>
                <summary className="cursor-pointer text-sm">Input and output schemas</summary>
                <Json value={{ input: tool.input_schema, output: tool.output_schema }} />
              </details>
              {data.can_manage && (
                <Button
                  onClick={() => permission.mutate({ server, tool })}
                  disabled={permission.isPending}
                  variant="secondary"
                  className="w-fit"
                  aria-label={`${tool.enabled ? "Disable" : "Enable"} ${tool.name}`}
                >
                  {tool.enabled ? "Disable tool" : "Enable tool"}
                </Button>
              )}
            </article>
          ))}
        </section>
      ))}
    </>
  );
}

export function Playground({ location, data }: { location: Location; data: Catalog }) {
  const [selected, setSelected] = useState("");
  const [raw, setRaw] = useState(false);
  const [invalid, setInvalid] = useState("");
  const testing = useInvoke(location);
  const list = data.servers.flatMap((server) => server.tools.map((tool) => ({ server, tool })));
  const choice = list.find(({ server, tool }) => selected === `${server.id}/${tool.name}`);
  if (!data.can_invoke)
    return (
      <Empty title="Read-only access" detail="Your role can read tool descriptions and history." />
    );
  if (!list.length)
    return (
      <Empty title="No discovered tools" detail="Discover servers in MCP Marketplace first." />
    );
  const fields = choice ? schemaFields(choice.tool.input_schema) : null;
  const required = choice
    ? (z.array(z.string()).safeParse(choice.tool.input_schema.required).data ?? [])
    : [];
  function submit(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    if (!choice || !choice.server.enabled || !choice.tool.enabled || testing.isPending) return;
    setInvalid("");
    testing.reset();
    try {
      const args = formArguments(new FormData(event.currentTarget), choice.tool.input_schema);
      if (JSON.stringify(args).length > 12000) throw new Error("Arguments exceed the size limit.");
      testing.mutate({ ...choice, args });
    } catch {
      setInvalid("Enter valid values for the tool schema.");
    }
  }
  return (
    <>
      <Field id="tool-select" label="Tool">
        <Select
          id="tool-select"
          value={selected}
          onChange={(event) => {
            testing.reset();
            setInvalid("");
            setRaw(false);
            setSelected(event.target.value);
          }}
        >
          <option value="">Select a tool</option>
          {list.map(({ server, tool }) => (
            <option key={`${server.id}/${tool.name}`} value={`${server.id}/${tool.name}`}>
              {tool.name} · {server.name}
            </option>
          ))}
        </Select>
      </Field>
      {choice && (
        <form onSubmit={submit} className={panel} key={selected}>
          <p className="text-sm text-muted">{choice.tool.description}</p>
          <p className="text-sm">
            Server {label(choice.server.status)} · Tool{" "}
            {choice.tool.enabled ? "enabled" : "disabled"}
          </p>
          {fields && (
            <label className="flex items-center gap-2 text-sm">
              <input
                type="checkbox"
                checked={raw}
                onChange={(event) => setRaw(event.target.checked)}
              />{" "}
              Edit JSON
            </label>
          )}
          {!fields || raw ? (
            <Field id="tool-json" label="JSON arguments">
              <textarea
                id="tool-json"
                name="_json"
                defaultValue="{}"
                maxLength={12000}
                className="min-h-28 w-full rounded border border-line bg-background p-3 font-mono text-sm"
              />
            </Field>
          ) : (
            fields.map(([key, field]) => {
              const options = z.array(z.string()).safeParse(field.enum).data;
              const id = `tool-${key}`;
              return (
                <Field key={key} id={id} label={label(key)}>
                  {options || field.type === "boolean" ? (
                    <Select id={id} name={key} required={required.includes(key)}>
                      <option value="">Select</option>
                      {(options ?? ["true", "false"]).map((value) => (
                        <option key={value}>{value}</option>
                      ))}
                    </Select>
                  ) : (
                    <Input
                      id={id}
                      name={key}
                      required={required.includes(key)}
                      maxLength={1500}
                      type={
                        field.format === "date"
                          ? "date"
                          : field.type === "number" || field.type === "integer"
                            ? "number"
                            : "text"
                      }
                      step={field.type === "number" ? "any" : undefined}
                      placeholder={field.type === "array" ? "12, 18, 24" : undefined}
                    />
                  )}
                </Field>
              );
            })
          )}
          {invalid && (
            <p role="alert" className="text-danger">
              {invalid}
            </p>
          )}
          <Button
            type="submit"
            className="w-fit"
            disabled={!choice.server.enabled || !choice.tool.enabled || testing.isPending}
          >
            {testing.isPending ? "Running…" : "Run tool"}
          </Button>
        </form>
      )}
      {testing.isError && <ErrorNotice error={testing.error} />}
      {testing.data && <Output value={testing.data} args={testing.variables?.args} />}
    </>
  );
}
