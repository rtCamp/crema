import { __ } from "../../boot";

/** Setup step and change statuses, kinds and site states, as the planner pages name and colour them. */
export const STATUS_OPTIONS = [
  { label: __("Proposed"), value: "Proposed" },
  { label: __("Applied"), value: "Applied" },
  { label: __("Partly applied"), value: "Partly applied" },
  { label: __("Failed"), value: "Failed" },
  { label: __("Reverted"), value: "Reverted" },
  { label: __("Skipped"), value: "Skipped" },
];

export const KIND_OPTIONS = [
  { label: __("Change"), value: "Change" },
  { label: __("Manual"), value: "Manual" },
  { label: __("Needs development"), value: "Needs development" },
];

const STATUS_THEMES = {
  Proposed: "gray",
  Applied: "green",
  "Partly applied": "amber",
  Failed: "red",
  Reverted: "violet",
  Skipped: "gray",
};

export function statusTheme(status) {
  return STATUS_THEMES[status] || "gray";
}

export function statusLabel(status) {
  return (
    STATUS_OPTIONS.find((option) => option.value === status)?.label ||
    status ||
    "—"
  );
}

export function kindTheme(kind) {
  return (
    { Change: "blue", Manual: "amber", "Needs development": "violet" }[kind] ||
    "gray"
  );
}

export function kindLabel(kind) {
  return (
    KIND_OPTIONS.find((option) => option.value === kind)?.label || kind || "—"
  );
}

export function siteStateLabel(state) {
  return (
    {
      New: __("New on the site"),
      Change: __("Changes the site"),
      Exists: __("Already on the site"),
    }[state] || state
  );
}

/** "R-01, R-03" → ["R-01", "R-03"] */
export function requirementIds(value) {
  return String(value || "")
    .split(/[\s,]+/)
    .filter(Boolean);
}

/** Filterable fields of a plan's steps; `quick` ones show in the bar above the list. */
export function stepFields(sections) {
  return [
    { name: "summary", label: __("Summary"), type: "Data", quick: true },
    {
      name: "section",
      label: __("Section"),
      type: "Select",
      quick: true,
      options: sections.map((section) => ({ label: section, value: section })),
    },
    {
      name: "status",
      label: __("Status"),
      type: "Select",
      options: STATUS_OPTIONS,
      quick: true,
    },
    {
      name: "kind",
      label: __("Kind"),
      type: "Select",
      options: KIND_OPTIONS,
      quick: true,
    },
    { name: "requirement_ids", label: __("Requirement"), type: "Data" },
    { name: "step_id", label: __("Step ID"), type: "Data" },
    {
      name: "target_doctype",
      label: __("Changes DocType"),
      type: "Link",
      doctype: "DocType",
    },
  ];
}

export const STEP_SORT = [
  { label: __("Position"), value: "position" },
  { label: __("Step ID"), value: "step_id" },
  { label: __("Status"), value: "status" },
  { label: __("Last updated"), value: "modified" },
];
