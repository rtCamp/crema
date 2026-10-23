import { dayjs } from "frappe-ui";
import { __ } from "./boot";

/** "—" for a value the server left out (null) because the user may not see it. */
export function display(value) {
  if (value === null || value === undefined || value === "") {
    return "—";
  }
  if (typeof value === "number") {
    return value.toLocaleString();
  }
  return String(value);
}

/** A server datetime ("YYYY-MM-DD HH:MM:SS") as a short local date and time. */
export function formatDateTime(value) {
  if (!value) {
    return "—";
  }
  const date = dayjs(value);
  if (!date.isValid()) {
    return String(value);
  }
  return date.isSame(dayjs(), "year")
    ? date.format("D MMM, HH:mm")
    : date.format("D MMM YYYY, HH:mm");
}

/** How long ago a server datetime was, e.g. "5 minutes ago". */
export function timeAgo(value) {
  if (!value) {
    return "—";
  }
  const date = dayjs(value);
  if (!date.isValid()) {
    return String(value);
  }
  const seconds = Math.max(0, dayjs().diff(date, "second"));
  if (seconds < 60) {
    return __("just now");
  }
  const minutes = Math.floor(seconds / 60);
  if (minutes < 60) {
    return minutes === 1
      ? __("1 minute ago")
      : __("{0} minutes ago", [minutes]);
  }
  const hours = Math.floor(minutes / 60);
  if (hours < 24) {
    return hours === 1 ? __("1 hour ago") : __("{0} hours ago", [hours]);
  }
  const days = Math.floor(hours / 24);
  if (days < 30) {
    return days === 1 ? __("yesterday") : __("{0} days ago", [days]);
  }
  return formatDateTime(value);
}

/** A JSON string or value, indented, for showing in a <pre> as text. */
export function prettyJson(value) {
  if (value === null || value === undefined || value === "") {
    return "";
  }
  if (typeof value === "string") {
    try {
      return JSON.stringify(JSON.parse(value), null, 2);
    } catch {
      return value;
    }
  }
  return JSON.stringify(value, null, 2);
}

/** Badge theme for a tool kind. */
export function kindTheme(kind) {
  return (
    {
      read: "blue",
      write: "amber",
      irreversible: "violet",
      destructive: "red",
    }[kind] || "gray"
  );
}

/** Label for a tool kind. */
export function kindLabel(kind) {
  return (
    {
      read: __("Read"),
      write: __("Write"),
      irreversible: __("Irreversible"),
      destructive: __("Destructive"),
    }[kind] ||
    kind ||
    "—"
  );
}

/** Badge theme for an action log result. */
export function resultTheme(result) {
  return (
    { Success: "green", Preview: "blue", Denied: "amber", Error: "red" }[
      result
    ] || "gray"
  );
}

/** Label for an action log result. */
export function resultLabel(result) {
  return (
    {
      Success: __("Success"),
      Preview: __("Preview"),
      Denied: __("Denied"),
      Error: __("Error"),
    }[result] ||
    result ||
    "—"
  );
}

/** Copy text to the clipboard; resolves to whether it worked. */
export async function copyText(text) {
  try {
    await navigator.clipboard.writeText(text);
    return true;
  } catch {
    const area = document.createElement("textarea");
    area.value = text;
    area.setAttribute("readonly", "");
    area.style.position = "fixed";
    area.style.opacity = "0";
    document.body.appendChild(area);
    area.select();
    let copied;
    try {
      copied = document.execCommand("copy");
    } catch {
      copied = false;
    }
    area.remove();
    return copied;
  }
}
