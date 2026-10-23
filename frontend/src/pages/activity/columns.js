import { __ } from "../../boot";

/** Filterable fields of Crema Action Log; `quick` ones show in the bar above the list. */
export const ACTIVITY_FIELDS = [
  {
    name: "result",
    label: __("Result"),
    type: "Select",
    quick: true,
    options: [
      { label: __("Success"), value: "Success" },
      { label: __("Preview"), value: "Preview" },
      { label: __("Denied"), value: "Denied" },
      { label: __("Error"), value: "Error" },
    ],
  },
  {
    name: "user",
    label: __("User"),
    type: "Link",
    doctype: "User",
    titleField: "full_name",
    quick: true,
  },
  { name: "tool", label: __("Tool"), type: "Data", quick: true },
  {
    name: "kind",
    label: __("Kind"),
    type: "Select",
    quick: true,
    options: [
      { label: __("Read"), value: "read" },
      { label: __("Write"), value: "write" },
      { label: __("Irreversible"), value: "irreversible" },
      { label: __("Destructive"), value: "destructive" },
    ],
  },
  {
    name: "gate",
    label: __("Gate"),
    type: "Select",
    options: [
      { label: __("MCP access"), value: "MCP access" },
      { label: __("Tool"), value: "Tool" },
      { label: __("Write access"), value: "Write access" },
      { label: __("Planner"), value: "Planner" },
      { label: __("Confirmation"), value: "Confirmation" },
      { label: __("Frappe permission"), value: "Frappe permission" },
    ],
  },
  { name: "creation", label: __("Date"), type: "DateRange", quick: true },
  {
    name: "ref_doctype",
    label: __("DocType"),
    type: "Link",
    doctype: "DocType",
  },
  { name: "ref_name", label: __("Record"), type: "Data" },
  { name: "client", label: __("Client"), type: "Data" },
  { name: "plan", label: __("Plan"), type: "Data" },
  { name: "duration_ms", label: __("Time taken (ms)"), type: "Int" },
];

export const ACTIVITY_SORT = [
  { label: __("Time"), value: "creation" },
  { label: __("Time taken"), value: "duration_ms" },
  { label: __("Response size"), value: "response_bytes" },
  { label: __("Tool"), value: "tool" },
];
