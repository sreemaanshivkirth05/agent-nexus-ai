# Manual frontend verification

- Launch the PostgreSQL, gateway and frontend processes using [Frontend setup](FRONTEND_SETUP.md).
- Register a synthetic username and sign in. Create an organization and first workspace. Verify the Command Center shows that organization, your owner role, the new workspace, and live gateway readiness.
- Open the workspace detail, update its name, and reload. Create a second organization and switch between both. Only the selected organization's records should appear.
- Use another browser context to register a recipient. Copy the user UUID from Profile & Security, create a development invitation as the owner, and accept it as the recipient. Verify a viewer can read workspaces and cannot edit them or open Members or Audit Logs.
- Verify organization edits, role changes, removal, and owner transfer from an authorized account. Check confirmations and final-owner protection before leaving.
- Verify Audit Logs shows actual successful changes, timestamps, outcomes and copyable request IDs.
- Open a second session, revoke it from the first, and reload the second. Change the password and sign in again. Sign out and attempt to open a protected page.
- Open System Health, confirm the configured database mode, and refresh the checks. Disconnect the browser network briefly and verify an unavailable state, then reconnect.
- Check 1440, 1280, 820 and 390 pixel widths, keyboard tab order, dialog focus, scrollable tables, both themes and reduced motion. Capture only pages without visible account or invitation secrets.
