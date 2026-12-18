import { render, screen } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { expect, it, vi } from "vitest";
import { AuthPage } from "@/features/auth/auth-page";
import { Button } from "@/components/ui/button";
import { Confirm } from "@/components/ui/dialog";
import { Empty, Loading } from "@/components/ui/feedback";
import { Tabs } from "@/components/ui/tabs";

const auth = vi.hoisted(() => ({ login: vi.fn(), register: vi.fn(), replace: vi.fn() }));
vi.mock("next/navigation", () => ({ useRouter: () => ({ replace: auth.replace }) }));
vi.mock("@/components/providers", () => ({
  useSession: () => ({ session: auth, state: { phase: "anonymous" } }),
}));

it("validates a registration before submitting credentials", async () => {
  const user = userEvent.setup();
  render(<AuthPage registering />);
  await user.type(screen.getByLabelText("Username"), "a");
  await user.type(screen.getByLabelText("Password"), "short");
  await user.click(screen.getByRole("button", { name: "Create account" }));
  expect(await screen.findByText("Use at least 12 characters.")).toBeVisible();
  expect(auth.register).not.toHaveBeenCalled();
});

it("registers, authenticates, and uses a fixed post-login destination", async () => {
  const user = userEvent.setup();
  render(<AuthPage registering />);
  await user.type(screen.getByLabelText("Username"), "sample-user");
  await user.type(screen.getByLabelText("Password"), "long fixture passphrase");
  await user.click(screen.getByRole("button", { name: "Create account" }));
  expect(auth.register).toHaveBeenCalledOnce();
  expect(auth.login).toHaveBeenCalledOnce();
  expect(auth.replace).toHaveBeenCalledWith("/organizations");
});

it("renders named loading and empty states", () => {
  render(
    <>
      <Loading label="Loading workspaces" />
      <Empty title="No workspaces" detail="Create one to get started." />
    </>,
  );
  expect(screen.getByRole("status", { name: "Loading workspaces" })).toBeVisible();
  expect(screen.getByText("No workspaces")).toBeVisible();
});

it("requires explicit dialog confirmation before a sensitive operation", async () => {
  const user = userEvent.setup();
  const action = vi.fn(async () => undefined);
  render(
    <Confirm
      trigger={<Button>Revoke invitation</Button>}
      title="Revoke invitation"
      description="The recipient cannot accept it."
      label="Confirm revoke"
      action={action}
    />,
  );
  await user.click(screen.getByRole("button", { name: "Revoke invitation" }));
  expect(screen.getByRole("dialog", { name: "Revoke invitation" })).toBeVisible();
  expect(action).not.toHaveBeenCalled();
  await user.click(screen.getByRole("button", { name: "Cancel" }));
  expect(screen.queryByRole("dialog")).not.toBeInTheDocument();
  await user.click(screen.getByRole("button", { name: "Revoke invitation" }));
  await user.click(screen.getByRole("button", { name: "Confirm revoke" }));
  expect(action).toHaveBeenCalledOnce();
});

it("switches tabs with the keyboard and hides the previous panel", async () => {
  const user = userEvent.setup();
  render(
    <Tabs
      label="Settings sections"
      items={[
        { label: "Account", content: "Account settings" },
        { label: "Sessions", content: "Active sessions" },
      ]}
    />,
  );
  screen.getByRole("tab", { name: "Account" }).focus();
  await user.keyboard("{ArrowRight}");
  expect(screen.getByRole("tab", { name: "Sessions" })).toHaveFocus();
  expect(screen.getByRole("tabpanel", { name: "Sessions" })).toHaveTextContent("Active sessions");
  expect(screen.queryByRole("tabpanel", { name: "Account" })).toBeNull();
});

it("switches tabs with the keyboard and hides the previous panel", async () => {
  const user = userEvent.setup();
  render(
    <Tabs
      label="Settings sections"
      items={[
        { label: "Account", content: "Account settings" },
        { label: "Sessions", content: "Active sessions" },
      ]}
    />,
  );
  screen.getByRole("tab", { name: "Account" }).focus();
  await user.keyboard("{ArrowRight}");
  expect(screen.getByRole("tab", { name: "Sessions" })).toHaveFocus();
  expect(screen.getByRole("tabpanel", { name: "Sessions" })).toHaveTextContent("Active sessions");
  expect(screen.queryByRole("tabpanel", { name: "Account" })).toBeNull();
});
