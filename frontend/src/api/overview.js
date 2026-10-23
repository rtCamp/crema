import { apiGet } from "./client";

const MODULE = "crema.api.console.overview";

/** The overview's figures for the last `days` days. */
export function getOverviewStats(days) {
  return apiGet(`${MODULE}.get_overview_stats`, { days });
}
