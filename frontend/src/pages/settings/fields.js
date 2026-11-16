import { __ } from "../../boot";

/**
 * Crema Settings' limits and switches, by group; the settings dialog shows each group in its tab.
 * A field with `dependsOn` is shown only while that switch is on, as its depends_on does in Desk.
 */
export const GROUPS = [
  {
    key: "writes",
    title: __("Writes"),
    description: __("How AI clients change data."),
    fields: [
      {
        name: "pause_writes",
        type: "check",
        label: __("Pause writes over MCP"),
        help: __("Kill switch: every connection becomes read-only at once."),
      },
      {
        name: "keep_form_filled_fields",
        type: "check",
        label: __("Keep form-filled fields from the AI"),
        help: __("The AI may not set fields the form fills in itself."),
      },
      {
        name: "confirmation_seconds",
        label: __("Confirmation lifetime (seconds)"),
        help: __("How long a preview's confirmation stays valid."),
      },
      {
        name: "confirm_in_card_only",
        type: "check",
        label: __("Confirm changes only in the approval card"),
        help: __(
          "The AI can't confirm a change itself; clients without the card can't make changes.",
        ),
      },
      {
        name: "max_plan_steps",
        label: __("Most steps in a plan"),
        help: __("The most changes one plan may hold."),
      },
      {
        name: "plan_idle_minutes",
        label: __("Plan idle time (minutes)"),
        help: __("A plan nobody runs for this long is dropped."),
      },
    ],
  },
  {
    key: "queries",
    title: __("Queries and listing"),
    description: __("Limits on what one read may cost."),
    fields: [
      {
        name: "max_statement_seconds",
        label: __("Statement time limit (seconds)"),
        help: __("A tool call's database queries stop after this long."),
      },
      {
        name: "default_page_length",
        label: __("Default page length"),
        help: __("Rows a list returns when the AI doesn't ask for a number."),
      },
      {
        name: "max_page_length",
        label: __("Most rows per list"),
        help: __("The most rows one list call returns."),
      },
      {
        name: "max_report_rows",
        label: __("Most report rows"),
        help: __("The most rows a report run returns."),
      },
    ],
  },
  {
    key: "registration",
    title: __("Registration"),
    description: __(
      "OAuth client registration is open to anyone, so it is rate-limited.",
    ),
    fields: [
      {
        name: "max_client_registrations_per_hour",
        label: __("Client registrations per hour"),
        help: __("The most AI clients that may register in an hour."),
      },
    ],
  },
  {
    key: "planner",
    title: __("Planner"),
    description: __(
      "Setup plans that consultants build from a client's requirements.",
    ),
    fields: [
      {
        name: "enable_planner",
        type: "check",
        label: __("Enable planner"),
        help: __(
          "Serve the planner's tools to users with the Crema Planner role.",
        ),
      },
      {
        name: "max_section_changes",
        dependsOn: "enable_planner",
        label: __("Most changes per section"),
        help: __("The most changes one section of a setup plan may hold."),
      },
      {
        name: "max_import_rows",
        dependsOn: "enable_planner",
        label: __("Most import rows"),
        help: __("The most rows one import may hold."),
      },
    ],
  },
];

/** The settings' DocType lists (rows of { document_type }). */
export const DOCTYPE_LISTS = [
  {
    name: "read_only_doctypes",
    label: __("Read-only DocTypes"),
    help: __("The AI may read these but never change them."),
  },
  {
    name: "planner_only_doctypes",
    label: __("Planner-only DocTypes"),
    help: __("Only users who may use the planner can change these."),
  },
  {
    name: "hidden_doctypes",
    label: __("Hidden DocTypes"),
    help: __("The AI can neither read nor change these."),
  },
];
