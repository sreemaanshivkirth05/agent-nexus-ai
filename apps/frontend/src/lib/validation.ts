import { z } from "zod";

const username = z.string().regex(/^[a-zA-Z0-9][a-zA-Z0-9_.-]{2,63}$/, {
  message: "Use 3–64 letters, numbers, periods, underscores, or hyphens.",
});
const currentPassword = z.string().min(1, "Enter your password.").max(256);
const newPassword = z.string().min(12, "Use at least 12 characters.").max(256);
export const loginInput = z.object({ username, password: currentPassword });
export const registrationInput = z.object({ username, password: newPassword });
export const passwordInput = z.object({
  current_password: currentPassword,
  new_password: newPassword,
});
export const resourceInput = z.object({
  name: z.string().trim().min(1, "Enter a name.").max(160),
  slug: z
    .string()
    .max(80)
    .regex(/^[a-z0-9]+(-[a-z0-9]+)*$/, {
      message: "Use lowercase letters, numbers, and single hyphens.",
    }),
});
export const inviteInput = z.object({
  intended_user_id: z.uuid("Enter the recipient’s user UUID."),
  role: z.enum(["admin", "member", "viewer"]),
});
export const acceptInput = z.object({
  token: z.string().min(1, "Enter the invitation token.").max(128),
});
