import { apiGet, frappeCall } from "./client";

const MODULE = "crema.api.console.tools";

/** Every tool the site serves, with its kind, roles and last week's calls. */
export function getTools() {
  return apiGet(`${MODULE}.get_tools`);
}

/** Switch a tool on or off for everyone. */
export function updateToolStatus(tool, enabled) {
  return frappeCall(`${MODULE}.update_tool_status`, { tool, enabled });
}
