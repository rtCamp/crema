import { apiGet, frappeCall } from "./client";

const ACCESS = "crema.api.console.access";
const USERS = "crema.api.console.users";

/** Everyone holding a Crema role, with their connections and recent use. */
export function getAccessOverview() {
  return apiGet(`${ACCESS}.get_access_overview`);
}

/** Whether `user` may call `tool` (on `doctype`), gate by gate. */
export function checkUserAccess({ user, tool, doctype }) {
  return apiGet(`${ACCESS}.check_user_access`, { user, tool, doctype });
}

/** One user's roles, connected apps and recent activity. */
export function getUserAccess(user) {
  return apiGet(`${USERS}.get_user_access`, { user });
}

/** Add or remove one Crema role. */
export function updateUserAccess(user, role, enabled) {
  return frappeCall(`${USERS}.update_user_access`, { user, role, enabled });
}

/** Sign a user out of every connected app, or of one (`client`). */
export function revokeUserConnections(user, client) {
  return frappeCall(
    `${USERS}.revoke_user_connections`,
    client ? { user, client } : { user },
  );
}
