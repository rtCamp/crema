import { frappeRequest, toast } from "frappe-ui";
import { __ } from "../boot";

/** GET a whitelisted method by its dotted path. Params must be scalars; empty ones are left out. */
export function apiGet(method, params = {}) {
  const clean = {};
  for (const [key, value] of Object.entries(params)) {
    if (value !== undefined && value !== null && value !== "") {
      clean[key] = value;
    }
  }
  return frappeRequest({ url: method, method: "GET", params: clean });
}

/** POST to a Frappe method, such as frappe.client.get_list. */
export function frappeCall(method, params = {}) {
  return frappeRequest({ url: method, method: "POST", params });
}

/** frappe.client.get_list, which applies the user's permissions. */
export function getList(
  doctype,
  { fields, filters, orFilters, orderBy, start = 0, pageLength = 0 } = {},
) {
  return frappeCall("frappe.client.get_list", {
    doctype,
    fields,
    filters,
    or_filters: orFilters,
    order_by: orderBy,
    limit_start: start,
    limit_page_length: pageLength,
  });
}

/** frappe.client.get: one document with its child tables. */
export function getDoc(doctype, name) {
  return frappeCall("frappe.client.get", { doctype, name: name || doctype });
}

/**
 * A document with what the user may do with it, through
 * frappe.desk.form.load.getdoc: { doc, permissions: { read, write, delete, ... } }.
 */
export async function getDocWithPermissions(doctype, name) {
  const response = await frappeCall("frappe.desk.form.load.getdoc", {
    doctype,
    name,
  });
  return {
    doc: (response.docs || [])[0] || null,
    permissions: response.docinfo?.permissions || {},
  };
}

/** The fields of a DocType, custom fields included, through frappe.desk.form.load.getdoctype. */
export async function getDoctypeFields(doctype) {
  const response = await frappeCall("frappe.desk.form.load.getdoctype", {
    doctype,
  });
  const meta = (response.docs || []).find((doc) => doc.name === doctype);
  return meta?.fields || [];
}

/** frappe.client.delete, as the user. */
export function deleteDoc(doctype, name) {
  return frappeCall("frappe.client.delete", { doctype, name });
}

/** frappe.client.set_value with several fields at once. */
export function setValues(doctype, name, values) {
  return frappeCall("frappe.client.set_value", {
    doctype,
    name: name || doctype,
    fieldname: values,
  });
}

/** Whether a request was refused for lack of permission. */
export function isForbidden(error) {
  return (
    Boolean(error) &&
    (error.status === 403 || error.exc_type === "PermissionError")
  );
}

/** The server's message for a failed request, as plain text. */
export function errorMessage(error) {
  if (!error) {
    return "";
  }
  if (isForbidden(error)) {
    return __("Not allowed.");
  }
  const messages = (error.messages || []).map(stripTags).filter(Boolean);
  return messages.join("\n") || __("Something went wrong. Please try again.");
}

/** Show a failed request as an error toast. */
export function toastError(error, title) {
  const message = errorMessage(error);
  if (title) {
    toast.error(title, { description: message });
  } else {
    toast.error(message);
  }
}

/** Server messages may carry markup; the console shows them as text only. */
function stripTags(text) {
  const doc = new DOMParser().parseFromString(String(text), "text/html");
  return (doc.body.textContent || "").trim();
}
