import { reactive } from "vue";

/**
 * What the server put in the page (crema/www/crema.py): the user, whether they
 * may open Desk, the MCP URL, the translations and which sections this user may
 * see and change.
 *
 * Every permission is decided again by the server on each request, so these
 * only decide what the console shows.
 */
export const boot = reactive({
  user: { name: "", full_name: "", user_image: null },
  desk_access: false,
  site_name: "",
  mcp_url: "",
  writes_paused: false,
  planner_enabled: false,
  translations: {},
  permissions: {},
});

/** Live state shared by the header, the sidebar and the pages. */
export const state = reactive({
  writesPaused: false,
  /** Breadcrumbs below "Crema", set by the open page: [{ label, route? }]. */
  crumbs: [],
  /** Whether the dialog that pauses or resumes writes over MCP is open. */
  pauseDialog: false,
  /** The settings dialog: open or not, and the tab it shows. */
  settings: { open: false, tab: "" },
});

export const SECTIONS = [
  "overview",
  "access",
  "tools",
  "skills",
  "activity",
  "settings",
  "planner",
];

/** Fill `boot` from the page, or, under `yarn dev`, from the session. */
export async function loadBoot() {
  let data = window.crema_boot;
  if (!data && import.meta.env.DEV) {
    data = await devBoot();
  }
  Object.assign(boot, data || {});
  boot.permissions = boot.permissions || {};
  boot.translations = boot.translations || {};
  state.writesPaused = Boolean(boot.writes_paused);
}

/**
 * The Vite dev server serves index.html without rendering its Jinja, so the
 * boot script never runs. Build a stand-in: every section is shown, and the
 * server still refuses what the user may not do. There is no CSRF token either,
 * so POST requests need `ignore_csrf` in the site's config while developing.
 */
async function devBoot() {
  console.warn("crema: no boot data (dev server); showing every section");
  let user = "Guest";
  try {
    const response = await fetch("/api/method/frappe.auth.get_logged_user");
    if (response.ok) {
      user = (await response.json()).message;
    }
  } catch {
    // Not signed in, or the bench is not running.
  }
  const permissions = {};
  for (const key of SECTIONS) {
    permissions[key] = true;
  }
  Object.assign(permissions, {
    revoke: true,
    tools_write: true,
    skills_write: true,
    skills_create: true,
    settings_write: true,
  });
  return {
    user: { name: user, full_name: user, user_image: null },
    site_name: window.location.hostname,
    mcp_url: `${window.location.origin}/mcp`,
    writes_paused: false,
    planner_enabled: true,
    translations: {},
    permissions,
  };
}

/** Whether the boot permissions allow `key` (a section or an action). */
export function can(key) {
  return Boolean(boot.permissions[key]);
}

/** The sections this user may open, in sidebar order. */
export function visibleSections() {
  return SECTIONS.filter((section) => can(section));
}

/**
 * Translate `text` through the boot translations and fill in {0}, {1}...
 * placeholders. Values are inserted as text; callers render the result with
 * text interpolation, never as HTML.
 */
export function __(text, args) {
  let message = boot.translations[text] || text;
  if (args && args.length) {
    message = message.replace(/\{(\d+)\}/g, (match, index) =>
      args[index] === undefined || args[index] === null
        ? match
        : String(args[index]),
    );
  }
  return message;
}
