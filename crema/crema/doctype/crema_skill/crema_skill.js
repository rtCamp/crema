// Copyright (c) 2026, rtCamp and contributors
// For license information, please see license.txt

const slugify = (text) =>
  (text || "")
    .toLowerCase()
    .replace(/[^a-z0-9]+/g, "-")
    .replace(/^-+|-+$/g, "");

frappe.ui.form.on("Crema Skill", {
  refresh(frm) {
    if (!frm.doc.is_standard) return;

    if (frm.doc.customised) {
      frm.set_intro(
        __(
          "{0} ships this skill, and it has been edited here, so migrate no longer updates it.",
          [frm.doc.app],
        ),
        "orange",
      );
      frm.add_custom_button(__("Reset to Standard"), () => {
        frappe.confirm(
          __("Replace the edits with the text {0} ships?", [frm.doc.app]),
          () => frm.call("reset_to_standard").then(() => frm.reload_doc()),
        );
      });
    } else {
      frm.set_intro(
        __(
          "{0} ships this skill, and migrate keeps it up to date. Editing it stops that; disabling it or changing its roles doesn't.",
          [frm.doc.app],
        ),
        "blue",
      );
    }
  },

  title(frm) {
    // Suggest a slug from the title, while the slug is empty or still the last suggestion.
    if (
      frm.is_new() &&
      (!frm.doc.slug || frm.doc.slug === frm.suggested_slug)
    ) {
      frm.suggested_slug = slugify(frm.doc.title);
      frm.set_value("slug", frm.suggested_slug);
    }
  },
});
