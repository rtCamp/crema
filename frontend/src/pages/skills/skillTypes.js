import { __ } from "../../boot";

/** Crema Skill's types, as the console names and colours them. */
export const typeOptions = [
  { label: __("Server instructions"), value: "Server Instructions" },
  { label: __("Resource"), value: "Resource" },
  { label: __("Prompt"), value: "Prompt" },
];

export function typeLabel(type) {
  return (
    typeOptions.find((option) => option.value === type)?.label || type || "—"
  );
}

export function typeTheme(type) {
  return (
    { "Server Instructions": "violet", Resource: "blue", Prompt: "green" }[
      type
    ] || "gray"
  );
}

export function typeIcon(type) {
  return (
    {
      "Server Instructions": "lucide-scroll-text",
      Resource: "lucide-book-open",
      Prompt: "lucide-message-square-text",
    }[type] || "lucide-file-text"
  );
}

/** How a client reaches the skill: its resource URI, its prompt name, or the server instructions. */
export function servedAs(skill) {
  if (skill.skill_type === "Resource") {
    return `erp://crema/skills/${skill.slug || ""}`;
  }
  if (skill.skill_type === "Prompt") {
    return skill.slug || "—";
  }
  return __("server instructions");
}

/** Filterable fields of Crema Skill; `quick` ones show in the bar above the list. */
export const SKILL_FIELDS = [
  { name: "title", label: __("Title"), type: "Data", quick: true },
  {
    name: "skill_type",
    label: __("Type"),
    type: "Select",
    options: typeOptions,
    quick: true,
  },
  {
    name: "enabled",
    label: __("Status"),
    type: "Select",
    quick: true,
    options: [
      { label: __("Enabled"), value: "1" },
      { label: __("Disabled"), value: "0" },
    ],
  },
  {
    name: "part_of",
    label: __("Part of"),
    type: "Link",
    doctype: "Crema Skill",
    titleField: "title",
    quick: true,
  },
  { name: "slug", label: __("Slug"), type: "Data" },
  {
    name: "is_standard",
    label: __("Standard"),
    type: "Select",
    options: [
      { label: __("Yes"), value: "1" },
      { label: __("No"), value: "0" },
    ],
  },
  {
    name: "customised",
    label: __("Customised"),
    type: "Select",
    options: [
      { label: __("Yes"), value: "1" },
      { label: __("No"), value: "0" },
    ],
  },
  { name: "app", label: __("App"), type: "Data" },
  { name: "description", label: __("Description"), type: "Data" },
];
