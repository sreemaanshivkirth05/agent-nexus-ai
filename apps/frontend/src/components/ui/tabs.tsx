"use client";

import { type ReactNode, useId, useState } from "react";
import { cn } from "@/lib/utils";

export function Tabs({
  label,
  items,
}: {
  label: string;
  items: { label: string; content: ReactNode }[];
}) {
  const id = useId();
  const [index, setIndex] = useState(0);
  return (
    <div className="grid gap-5">
      <div
        role="tablist"
        aria-label={label}
        className="flex gap-1 border-b border-line"
        onKeyDown={(event) => {
          const directions = { ArrowLeft: -1, ArrowRight: 1 };
          const keys = Object.keys(directions).concat("Home", "End");
          if (!keys.includes(event.key)) return;
          event.preventDefault();
          const next =
            event.key === "Home"
              ? 0
              : event.key === "End"
                ? items.length - 1
                : (index + directions[event.key as keyof typeof directions] + items.length) %
                  items.length;
          setIndex(next);
          document.getElementById(`${id}-tab-${next}`)?.focus();
        }}
      >
        {items.map((item, position) => (
          <button
            key={item.label}
            type="button"
            role="tab"
            id={`${id}-tab-${position}`}
            aria-controls={`${id}-panel-${position}`}
            aria-selected={index === position}
            tabIndex={index === position ? 0 : -1}
            onClick={() => setIndex(position)}
            className={cn(
              "border-b-2 border-transparent px-3 py-2.5 font-medium text-muted",
              index === position && "border-accent text-accent",
            )}
          >
            {item.label}
          </button>
        ))}
      </div>
      {items.map((item, position) => (
        <section
          key={item.label}
          role="tabpanel"
          id={`${id}-panel-${position}`}
          aria-labelledby={`${id}-tab-${position}`}
          tabIndex={0}
          hidden={index !== position}
        >
          {index === position && item.content}
        </section>
      ))}
    </div>
  );
}
