"use client";

import { flexRender, getCoreRowModel, type ColumnDef, useReactTable } from "@tanstack/react-table";
import { ChevronLeft, ChevronRight } from "lucide-react";
import { Button } from "./button";

export function DataTable<T>({
  data,
  columns,
  label,
  rowId,
}: {
  data: T[];
  columns: ColumnDef<T>[];
  label: string;
  rowId: (row: T) => string;
}) {
  // Keep the table instance inside this component. Its render functions are never memoized.
  // eslint-disable-next-line react-hooks/incompatible-library
  const table = useReactTable({
    data,
    columns,
    getRowId: rowId,
    getCoreRowModel: getCoreRowModel(),
  });
  return (
    <div
      role="region"
      aria-label={`${label} table`}
      tabIndex={0}
      className="overflow-x-auto rounded-[var(--radius)] border border-line bg-surface"
    >
      <table className="w-full min-w-md text-left">
        <caption className="sr-only">{label}</caption>
        <thead className="border-b border-line bg-raised text-xs font-medium text-muted">
          {table.getHeaderGroups().map((group) => (
            <tr key={group.id}>
              {group.headers.map((header) => (
                <th key={header.id} scope="col" className="px-4 py-3">
                  {flexRender(header.column.columnDef.header, header.getContext())}
                </th>
              ))}
            </tr>
          ))}
        </thead>
        <tbody className="divide-y divide-line">
          {table.getRowModel().rows.map((row) => (
            <tr key={row.id} className="hover:bg-raised/50">
              {row.getVisibleCells().map((cell) => (
                <td key={cell.id} className="px-4 py-3.5">
                  {flexRender(cell.column.columnDef.cell, cell.getContext())}
                </td>
              ))}
            </tr>
          ))}
        </tbody>
      </table>
    </div>
  );
}

export const PAGE_SIZE = 25;
export function pageQuery(offset: number) {
  return `?limit=${PAGE_SIZE + 1}&offset=${offset}`;
}

export function Pagination({
  offset,
  hasNext,
  change,
  pageSize = PAGE_SIZE,
  maxOffset = 10000,
}: {
  offset: number;
  hasNext: boolean;
  change: (offset: number) => void;
  pageSize?: number;
  maxOffset?: number;
}) {
  return (
    <nav
      aria-label="Pagination"
      className="mt-4 flex items-center justify-end gap-2 text-sm text-muted"
    >
      <span className="mr-1">Page {offset / pageSize + 1}</span>
      <Button
        variant="secondary"
        size="icon"
        aria-label="Previous page"
        disabled={offset === 0}
        onClick={() => change(offset - pageSize)}
      >
        <ChevronLeft />
      </Button>
      <Button
        variant="secondary"
        size="icon"
        aria-label="Next page"
        disabled={!hasNext || offset >= maxOffset}
        onClick={() => change(offset + pageSize)}
      >
        <ChevronRight />
      </Button>
    </nav>
  );
}
