# Design system

Agent Nexus uses a charcoal navigation rail, slate surfaces, thin borders, and a restrained lavender accent. The default theme is dark, with an optional light theme. Both share the same semantic CSS variables in [globals.css](../apps/frontend/src/app/globals.css). System sans-serif and a local monospace stack avoid network font dependencies. Screens contain operational information and actions from the gateway. Future agent modules are documented in the roadmap.

| Token | Use |
| --- | --- |
| `background`, `sidebar`, `surface`, `raised` | Main canvas, navigation, panels, tables and raised controls |
| `foreground`, `muted`, `dim` | Main text, supporting descriptions and labels |
| `line`, `accent`, `accent-surface` | Separators, navigation selection, focused actions and supporting icons |
| `success`, `warning`, `danger` | Status and validation. Status indicators always include text. |
| `--radius`, `--popover-shadow` | Seven-pixel control and panel radius, with stronger elevation reserved for overlays |

Buttons and fields use consistent 36–40 pixel control heights and forms use a four-pixel spacing scale. Radix primitives handle focus inside dialogs, dropdown menus, and tooltips. Tabs support arrows, Home, and End. Tables keep header and cell semantics and scroll inside a labeled, focusable region. The sidebar collapses on desktop and exposes a named navigation control on small screens. The shell supplies a skip link and visible focus styles. Motion respects reduced-motion preferences.

The design targets WCAG 2.2 AA. Automated checks and keyboard and viewport scenarios cover the tested screens. They do not certify the whole application. Search and date filters require matching backend contracts before appearing in paginated interfaces.
