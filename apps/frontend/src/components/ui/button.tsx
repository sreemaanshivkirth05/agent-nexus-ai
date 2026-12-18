import { Slot } from "@radix-ui/react-slot";
import { cva, type VariantProps } from "class-variance-authority";
import type { ComponentProps } from "react";
import { cn } from "@/lib/utils";

const buttonVariants = cva(
  "inline-flex min-h-9 shrink-0 items-center justify-center gap-2 rounded-[var(--radius)] border text-sm font-semibold transition-colors disabled:pointer-events-none disabled:opacity-45 [&_svg]:size-4 [&_svg]:shrink-0",
  {
    variants: {
      variant: {
        primary: "border-transparent bg-primary text-primary-ink hover:opacity-90",
        secondary: "border-line bg-surface text-foreground hover:bg-raised",
        ghost: "border-transparent text-muted hover:bg-raised hover:text-foreground",
        danger: "border-danger/50 text-danger hover:bg-danger/10",
      },
      size: { default: "px-3.5", icon: "size-9 px-0", small: "min-h-8 px-2.5 text-xs" },
    },
    defaultVariants: { variant: "primary", size: "default" },
  },
);

export function Button({
  asChild,
  variant,
  size,
  className,
  type,
  ...properties
}: ComponentProps<"button"> & VariantProps<typeof buttonVariants> & { asChild?: boolean }) {
  const Tag = asChild ? Slot : "button";
  return (
    <Tag
      className={cn(buttonVariants({ variant, size }), className)}
      {...(!asChild && { type: type ?? "button" })}
      {...properties}
    />
  );
}
