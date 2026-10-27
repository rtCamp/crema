import { __ } from "../../boot";

/** Filter operators by field type, as Helpdesk's filter/filter.ts offers them. */
export function operatorsFor(type) {
  const equality = [
    { label: __("equals"), value: "=" },
    { label: __("not equals"), value: "!=" },
  ];
  const text = [
    { label: __("like"), value: "like" },
    { label: __("not like"), value: "not like" },
    ...equality,
    { label: __("is"), value: "is" },
  ];
  const number = [
    ...equality,
    { label: __(">"), value: ">" },
    { label: __("<"), value: "<" },
    { label: __(">="), value: ">=" },
    { label: __("<="), value: "<=" },
  ];
  if (type === "Int" || type === "Date") {
    return number;
  }
  if (type === "Select" || type === "Link" || type === "Check") {
    return [...equality, { label: __("is"), value: "is" }];
  }
  return text;
}

export function defaultOperator(type) {
  return ["Data", "Text"].includes(type) || !type
    ? "like"
    : type === "Date"
      ? ">="
      : "=";
}

/** What a condition's value is stored as: "%text%" for like, the value otherwise. */
export function storedValue(operator, value) {
  return ["like", "not like"].includes(operator) &&
    value &&
    !String(value).includes("%")
    ? `%${value}%`
    : value;
}

export function shownValue(value) {
  return typeof value === "string" ? value.replaceAll("%", "") : value;
}
