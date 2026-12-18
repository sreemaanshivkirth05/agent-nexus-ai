"use client";

import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { useState } from "react";
import { z } from "zod";
import { useSession } from "@/components/providers";
import { Button } from "@/components/ui/button";
import { Empty, ErrorNotice, Loading } from "@/components/ui/feedback";
import { Field, Input, Select } from "@/components/ui/fields";
import { Pagination } from "@/components/ui/table";
import { tenantKey } from "@/lib/permissions";
import { dateTime } from "@/lib/utils";
import { LIMIT, Output, panel, useInvoke } from "./common";
import { type Catalog, type Location, apiBase, datasetSchema, documentSchema } from "./contracts";

export function Datasets({ location, data }: { location: Location; data: Catalog }) {
  const { session } = useSession();
  const client = useQueryClient();
  const [selected, setSelected] = useState("");
  const [entity, setEntity] = useState("equipment");
  const [name, setName] = useState("");
  const action = useInvoke(location);
  const prefix = `${apiBase(location)}/datasets`;
  const key = tenantKey(location.org, "mcp", location.workspace, "datasets");
  const datasets = useQuery({
    queryKey: key,
    queryFn: async ({ signal }) =>
      (await session.call(prefix, z.array(datasetSchema), { signal })).data,
  });
  const create = useMutation({
    mutationFn: async () =>
      (await session.call(prefix, datasetSchema, { method: "POST", body: { name } })).data,
    onSuccess: async (result) => {
      setName("");
      setSelected(result.id);
      await client.invalidateQueries({ queryKey: key });
    },
  });
  const server = data.servers.find((item) => item.id === "database");
  const choices = [
    ["preview_dataset", "Inspect rows", { entity }],
    ["get_revenue_by_period", "View revenue", { start: "2026-08-01", end: "2026-09-30" }],
    ["get_equipment_utilization", "View utilization", {}],
    ["get_overdue_invoices", "View overdue invoices", { as_of: "2026-10-15" }],
  ] as const;
  return (
    <>
      {data.can_manage && (
        <form
          className={panel}
          onSubmit={(event) => {
            event.preventDefault();
            if (!create.isPending && name.trim().length >= 3) create.mutate();
          }}
        >
          <Field id="dataset-name" label="Synthetic dataset name">
            <Input
              id="dataset-name"
              value={name}
              onChange={(event) => setName(event.target.value)}
              required
              minLength={3}
              maxLength={100}
            />
          </Field>
          <Button type="submit" className="w-fit" disabled={create.isPending}>
            Generate dataset
          </Button>
        </form>
      )}
      {create.isError && <ErrorNotice error={create.error} />}
      {datasets.isPending ? (
        <Loading label="Loading synthetic datasets" />
      ) : datasets.isError ? (
        <ErrorNotice error={datasets.error} retry={datasets.refetch} />
      ) : datasets.data.length === 0 ? (
        <Empty
          title="No synthetic datasets"
          detail="An administrator can generate equipment rental sample data."
        />
      ) : (
        <section className={panel}>
          <Field id="dataset-select" label="Synthetic dataset">
            <Select
              id="dataset-select"
              value={selected}
              onChange={(event) => {
                setSelected(event.target.value);
                action.reset();
              }}
            >
              <option value="">Select a dataset</option>
              {datasets.data.map((item) => (
                <option value={item.id} key={item.id}>
                  {item.name} · seed {item.seed}
                </option>
              ))}
            </Select>
          </Field>
          {selected && (
            <>
              <p className="text-sm text-muted">
                Synthetic records. Revenue covers August–September 2026. Invoice aging uses October
                15, 2026.
              </p>
              <Field id="dataset-entity" label="Source table">
                <Select
                  id="dataset-entity"
                  value={entity}
                  onChange={(event) => setEntity(event.target.value)}
                >
                  {["customers", "equipment", "rentals", "invoices"].map((name) => (
                    <option key={name}>{name}</option>
                  ))}
                </Select>
              </Field>
              <div className="flex flex-wrap gap-2">
                {choices.map(([name, title, args]) => {
                  const tool = server?.tools.find((item) => item.name === name);
                  return (
                    <Button
                      variant="secondary"
                      key={name}
                      disabled={
                        !server?.enabled || !tool?.enabled || !data.can_invoke || action.isPending
                      }
                      onClick={() =>
                        server &&
                        tool &&
                        action.mutate({ server, tool, args: { ...args, dataset_id: selected } })
                      }
                    >
                      {title}
                    </Button>
                  );
                })}
              </div>
              <p className="text-xs text-muted">
                Workspace permissions determine which Database MCP tools can run.
              </p>
            </>
          )}
        </section>
      )}
      {action.isError && <ErrorNotice error={action.error} />}
      {action.data && <Output value={action.data} />}
    </>
  );
}

export function Documents({ location, data }: { location: Location; data: Catalog }) {
  const { session } = useSession();
  const client = useQueryClient();
  const [file, setFile] = useState<File>();
  const [invalid, setInvalid] = useState("");
  const [offset, setOffset] = useState(0);
  const open = useInvoke(location);
  const prefix = `${apiBase(location)}/documents`;
  const listKey = tenantKey(location.org, "mcp", location.workspace, "documents");
  const docs = useQuery({
    queryKey: [...listKey, offset],
    queryFn: async ({ signal }) =>
      (
        await session.call(
          `${prefix}?limit=${LIMIT + 1}&offset=${offset}`,
          z.array(documentSchema),
          { signal },
        )
      ).data,
  });
  const upload = useMutation({
    mutationFn: async (selected: File) =>
      session.call(`${prefix}?filename=${encodeURIComponent(selected.name)}`, documentSchema, {
        method: "POST",
        rawBody: selected,
      }),
    onSuccess: async () => {
      setFile(undefined);
      setOffset(0);
      await client.invalidateQueries({ queryKey: listKey });
    },
  });
  const server = data.servers.find((entry) => entry.id === "document");
  return (
    <>
      {data.can_invoke && (
        <form
          className={panel}
          onSubmit={(event) => {
            event.preventDefault();
            if (
              !file ||
              file.size > 4 * 1024 * 1024 ||
              !/\.(pdf|docx|txt|csv|xlsx)$/i.test(file.name)
            ) {
              setInvalid("Choose a supported file up to 4 MiB.");
              return;
            }
            setInvalid("");
            upload.mutate(file);
          }}
        >
          <Field id="document-file" label="Workspace file">
            <Input
              id="document-file"
              type="file"
              accept=".pdf,.docx,.txt,.csv,.xlsx"
              required
              key={upload.data?.data.id ?? "new-file"}
              onChange={(event) => {
                setInvalid("");
                setFile(event.target.files?.[0]);
              }}
            />
          </Field>
          <p className="text-sm text-muted">
            PDF, DOCX, TXT, CSV, or XLSX. Maximum 4 MiB per file.
          </p>
          {invalid && (
            <p role="alert" className="text-danger">
              {invalid}
            </p>
          )}
          {upload.isError && <ErrorNotice error={upload.error} />}
          <Button type="submit" className="w-fit" disabled={upload.isPending}>
            Upload document
          </Button>
        </form>
      )}
      {docs.isPending ? (
        <Loading label="Loading documents" />
      ) : docs.isError ? (
        <ErrorNotice error={docs.error} retry={docs.refetch} />
      ) : docs.data.length === 0 && !offset ? (
        <Empty
          title="No uploaded documents"
          detail="Files uploaded to this workspace appear here."
        />
      ) : (
        <>
          <ul className="grid gap-3">
            {docs.data.slice(0, LIMIT).map((item) => {
              const tool = server?.tools.find(
                (value) =>
                  value.name ===
                  (item.format === "xlsx" || item.format === "csv"
                    ? "read_spreadsheet_preview"
                    : "extract_document_text"),
              );
              return (
                <li key={item.id} className={panel}>
                  <h2 className="break-words font-semibold">{item.filename}</h2>
                  <p className="text-sm text-muted">
                    {item.format.toUpperCase()} · {item.size_bytes} bytes ·{" "}
                    {dateTime(item.created_at)}
                  </p>
                  <details>
                    <summary className="text-sm">Integrity checksum</summary>
                    <code className="break-all text-xs">{item.sha256}</code>
                  </details>
                  <Button
                    variant="secondary"
                    className="w-fit"
                    disabled={
                      !server?.enabled || !tool?.enabled || !data.can_invoke || open.isPending
                    }
                    onClick={() =>
                      server &&
                      tool &&
                      open.mutate({ server, tool, args: { document_id: item.id } })
                    }
                  >
                    Preview {item.filename}
                  </Button>
                </li>
              );
            })}
          </ul>
          <Pagination
            pageSize={LIMIT}
            maxOffset={2000}
            offset={offset}
            hasNext={docs.data.length > LIMIT}
            change={setOffset}
          />
        </>
      )}
      {open.isError && <ErrorNotice error={open.error} />}
      {open.data && <Output value={open.data} />}
    </>
  );
}
