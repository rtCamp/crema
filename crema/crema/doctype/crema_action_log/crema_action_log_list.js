// Copyright (c) 2026, rtCamp and contributors
// For license information, please see license.txt

const RESULT_COLOURS = {
  Success: "green",
  Preview: "blue",
  Denied: "orange",
  Error: "red",
};

frappe.listview_settings["Crema Action Log"] = {
  get_indicator(doc) {
    return [
      __(doc.result),
      RESULT_COLOURS[doc.result] || "gray",
      `result,=,${doc.result}`,
    ];
  },
};
