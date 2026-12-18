"use client";

import { zodResolver } from "@hookform/resolvers/zod";
import { useId, useState } from "react";
import { useForm } from "react-hook-form";
import { Button } from "@/components/ui/button";
import { ErrorNotice } from "@/components/ui/feedback";
import { Field, Input } from "@/components/ui/fields";
import type { Resource } from "@/lib/contracts";
import { resourceInput } from "@/lib/validation";

export function ResourceForm({
  initial,
  label,
  action,
  cancel,
}: {
  initial?: Resource;
  label: string;
  action: (values: Resource) => Promise<void>;
  cancel?: () => void;
}) {
  const key = useId();
  const [error, setError] = useState<unknown>(null);
  const form = useForm<Resource>({
    resolver: zodResolver(resourceInput),
    defaultValues: initial ?? { name: "", slug: "" },
  });
  const { errors, isSubmitting } = form.formState;
  const name = `${key}-name`;
  const slug = `${key}-slug`;
  return (
    <form
      noValidate
      className="grid gap-4"
      onSubmit={form.handleSubmit(async (values) => {
        setError(null);
        try {
          await action(values);
        } catch (failure) {
          setError(failure);
        }
      })}
    >
      <Field id={name} label="Name" error={errors.name?.message}>
        <Input
          id={name}
          autoComplete="off"
          maxLength={160}
          aria-invalid={!!errors.name}
          aria-describedby={errors.name ? `${name}-error` : undefined}
          {...form.register("name")}
        />
      </Field>
      <Field id={slug} label="Slug" error={errors.slug?.message}>
        <Input
          id={slug}
          autoComplete="off"
          spellCheck={false}
          autoCapitalize="none"
          maxLength={80}
          aria-invalid={!!errors.slug}
          aria-describedby={errors.slug ? `${slug}-error` : undefined}
          {...form.register("slug")}
        />
      </Field>
      {error !== null && <ErrorNotice error={error} />}
      <div className="flex flex-wrap justify-end gap-2">
        {cancel && (
          <Button variant="secondary" onClick={cancel}>
            Cancel
          </Button>
        )}
        <Button
          type="submit"
          disabled={isSubmitting || (initial !== undefined && !form.formState.isDirty)}
        >
          {isSubmitting ? "Saving…" : label}
        </Button>
      </div>
    </form>
  );
}
