import { frappeCall } from "./client";

/** Other Frappe apps the user may open, from frappe.apps.get_apps. */
export function getApps() {
  return frappeCall("frappe.apps.get_apps");
}

/** Installed apps' versions. */
export function getVersions() {
  return frappeCall("frappe.utils.change_log.get_versions");
}

/** End the session. */
export function logout() {
  return frappeCall("logout");
}
