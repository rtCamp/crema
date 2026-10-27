import { __ } from "../../boot";

/** The Crema roles, in plain words: what each lets a user do through the AI. */
export const ROLES = [
  {
    role: "Crema User",
    key: "can_connect",
    label: __("Can connect"),
    description: __(
      "Connect an AI client and read whatever their own ERP permissions allow.",
    ),
  },
  {
    role: "Crema Write User",
    key: "can_write",
    label: __("Can make changes"),
    description: __(
      "Create, change and delete records through the AI. Each change still needs their ERP permission and their confirmation.",
    ),
    needsUser: true,
  },
  {
    role: "Crema Planner",
    key: "may_plan",
    label: __("Can plan setups"),
    description: __(
      "Build and apply setup plans from a client's requirements, while the planner is on in Settings.",
    ),
    needsUser: true,
  },
  {
    role: "Crema Manager",
    key: "edits_skills",
    label: __("Edits skills"),
    description: __(
      "Edit the skills and guidelines the AI reads, here in the console.",
    ),
  },
];

/** Capability chips for a user row: [{ label, theme }]. */
export function capabilityChips(
  roles,
  { enabled = true, writesPaused = false, plannerEnabled = true } = {},
) {
  const held = new Set(roles || []);
  const chips = [];
  if (!held.has("Crema User")) {
    return chips;
  }
  chips.push({ label: __("Can connect"), theme: "blue" });
  if (held.has("Crema Write User")) {
    chips.push({
      label: writesPaused
        ? __("Can make changes (paused)")
        : __("Can make changes"),
      theme: writesPaused ? "gray" : "amber",
    });
  }
  if (held.has("Crema Planner")) {
    chips.push({
      label: plannerEnabled
        ? __("Can plan setups")
        : __("Can plan setups (planner off)"),
      theme: plannerEnabled ? "violet" : "gray",
    });
  }
  if (held.has("Crema Manager")) {
    chips.push({ label: __("Edits skills"), theme: "green" });
  }
  if (!enabled) {
    return chips.map((chip) => ({ ...chip, theme: "gray" }));
  }
  return chips;
}
