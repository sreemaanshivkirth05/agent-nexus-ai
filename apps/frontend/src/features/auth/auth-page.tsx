"use client";

import { zodResolver } from "@hookform/resolvers/zod";
import { ArrowRight, Building2, KeyRound, ListChecks } from "lucide-react";
import Link from "next/link";
import { useRouter } from "next/navigation";
import { useState } from "react";
import { useForm } from "react-hook-form";
import { Brand } from "@/components/brand";
import { useSession } from "@/components/providers";
import { Button } from "@/components/ui/button";
import { ErrorNotice } from "@/components/ui/feedback";
import { Field, Input } from "@/components/ui/fields";
import { loginInput, registrationInput } from "@/lib/validation";

export function AuthPage({ registering = false }: { registering?: boolean }) {
  const { session, state } = useSession();
  const router = useRouter();
  const [error, setError] = useState<unknown>(null);
  const form = useForm<{ username: string; password: string }>({
    resolver: zodResolver(registering ? registrationInput : loginInput),
    defaultValues: { username: "", password: "" },
  });
  const { errors, isSubmitting } = form.formState;

  return (
    <main className="min-h-dvh lg:grid lg:grid-cols-[minmax(22rem,0.85fr)_1.15fr]">
      <div className="hidden flex-col border-r border-line bg-sidebar px-12 py-10 lg:flex xl:px-18">
        <Brand />
        <div className="my-auto max-w-md">
          <h2 className="text-4xl leading-tight font-semibold tracking-tight xl:text-5xl">
            Organization administration
          </h2>
          <ul className="mt-8 grid gap-4 text-muted">
            <li className="flex items-center gap-3">
              <Building2 className="size-4 text-accent" /> Organizations and workspaces
            </li>
            <li className="flex items-center gap-3">
              <KeyRound className="size-4 text-accent" /> Membership and session management
            </li>
            <li className="flex items-center gap-3">
              <ListChecks className="size-4 text-accent" /> Tenant audit history
            </li>
          </ul>
        </div>
      </div>
      <div className="mx-auto grid min-h-dvh w-full max-w-108 content-center gap-6 px-6 py-12">
        <div className="lg:hidden">
          <Brand />
        </div>
        <div>
          <h1 className="text-3xl font-semibold tracking-tight">
            {registering ? "Create your account" : "Sign in"}
          </h1>
          <p className="mt-2 text-muted">
            {registering
              ? "Choose a username and a passphrase."
              : "Sign in to your Agent Nexus account."}
          </p>
        </div>
        {state.phase === "authenticated" ? (
          <Button asChild>
            <Link href="/organizations">
              Continue to organizations <ArrowRight />
            </Link>
          </Button>
        ) : (
          <form
            noValidate
            className="grid gap-4"
            onSubmit={form.handleSubmit(async (values) => {
              setError(null);
              try {
                if (registering) await session.register(values);
                await session.login(values);
                router.replace("/organizations");
              } catch (failure) {
                setError(failure);
              }
            })}
          >
            <Field id="account-username" label="Username" error={errors.username?.message}>
              <Input
                id="account-username"
                autoComplete="username"
                autoCapitalize="none"
                spellCheck={false}
                maxLength={64}
                aria-invalid={!!errors.username}
                aria-describedby={errors.username ? "account-username-error" : undefined}
                {...form.register("username")}
              />
            </Field>
            <Field id="account-password" label="Password" error={errors.password?.message}>
              <Input
                id="account-password"
                type="password"
                autoComplete={registering ? "new-password" : "current-password"}
                maxLength={256}
                aria-invalid={!!errors.password}
                aria-describedby={errors.password ? "account-password-error" : undefined}
                {...form.register("password")}
              />
            </Field>
            {error !== null && <ErrorNotice error={error} />}
            <Button type="submit" disabled={isSubmitting || state.phase === "loading"}>
              {isSubmitting ? "Working…" : registering ? "Create account" : "Sign in"}{" "}
              <ArrowRight />
            </Button>
          </form>
        )}
        <p className="text-sm text-muted">
          {registering ? "Already have an account?" : "New to Agent Nexus?"}{" "}
          <Link
            className="font-semibold text-accent underline-offset-4 hover:underline"
            href={registering ? "/login" : "/register"}
          >
            {registering ? "Sign in" : "Create an account"}
          </Link>
        </p>
      </div>
    </main>
  );
}
