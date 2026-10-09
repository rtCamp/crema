// Opens a draft made by the MCP tool prefill_form as a new, unsaved form: /app/mcp-prefill/<token>.
//
// The values are set one at a time, in form order, the way a person would enter them, so the form's
// own scripts and fetches run (a Link fills in the fields fetched from it, a child row's item fills in
// its rate, and so on). The form then shows which values, if any, its scripts changed. Nothing is
// saved: the user reviews the form and saves it. See rtcamp_mcp/mcp/prefill.py.
//
// Browsers keep this script cached until the Page's modified time changes, so after changing it,
// update "modified" in mcp_prefill.json (migrate then imports the page again).
(() => {
  // Tokens already opened in this tab, so coming back to this page doesn't fill in a second form.
  const opened = new Set();
  const FORM_WAIT_SECONDS = 15;

  frappe.pages["mcp-prefill"].on_page_load = (wrapper) => {
    frappe.ui.make_app_page({
      parent: wrapper,
      title: __("Prefilled Form"),
      single_column: true,
    });
  };

  frappe.pages["mcp-prefill"].on_page_show = (wrapper) => {
    open_draft(wrapper.page, frappe.get_route()[1]);
  };

  async function open_draft(page, token) {
    if (opened.has(token)) {
      show(
        page,
        __(
          "This form was already opened. To start again, open the link from your AI assistant again.",
        ),
      );
      return;
    }
    show(page, __("Opening the form…"));

    let draft;
    try {
      draft = await frappe.xcall("rtcamp_mcp.mcp.prefill.get_prefill_draft", {
        token,
      });
    } catch {
      // The server's own message (expired, not allowed, ...) has been shown in a dialog.
      show(
        page,
        __("This form can't be opened. Ask your AI assistant for it again."),
      );
      return;
    }
    opened.add(token);

    await frappe.model.with_doctype(draft.doctype);
    // Required tables start with an empty row, as on the desk's own new-form route
    // (frappe/public/js/frappe/views/formview.js, render_new_doc).
    const doc = frappe.model.get_new_doc(draft.doctype, null, null, true);
    const empty_rows = starting_rows(doc);
    // Replace this page in the browser history, so Back leaves the form rather than reopening it.
    frappe.route_flags.replace_route = true;
    frappe.set_route("Form", draft.doctype, doc.name);

    const frm = await wait_for_form(draft.doctype, doc.name);
    if (!frm) {
      frappe.msgprint(
        __("The form took too long to open. Reload the page to try again."),
      );
      return;
    }
    await fill(frm, draft, empty_rows);
  }

  function show(page, text) {
    page.main.html(
      `<p class="text-muted" style="padding: var(--padding-lg)">${frappe.utils.escape_html(text)}</p>`,
    );
  }

  // The new form, once it is shown and its onload and refresh scripts have finished.
  async function wait_for_form(doctype, name) {
    for (let waited = 0; waited < FORM_WAIT_SECONDS; waited += 0.1) {
      // Where the desk keeps the form view of each DocType (frappe/public/js/frappe/views/formview.js).
      const frm =
        frappe.views.formview?.[frappe.router.doctype_layout || doctype]?.frm;
      if (
        frm &&
        frm.doctype === doctype &&
        frm.docname === name &&
        frm.fields_dict
      ) {
        await frappe.after_ajax();
        return frm;
      }
      await frappe.timeout(0.1);
    }
    return null;
  }

  async function fill(frm, draft, empty_rows) {
    const asked = [];

    for (const [fieldname, value] of draft.fields) {
      const item = {
        doc: frm.doc,
        fieldname,
        value,
        label: label(frm.doctype, fieldname),
      };
      asked.push(item);
      try {
        await frm.set_value(fieldname, value);
      } catch {
        item.failed = true;
      }
      // Fetches and scripts this value started finish before the next one is set.
      await frappe.after_ajax();
    }

    for (const table of draft.tables) {
      const table_label = label(frm.doctype, table.fieldname);
      const empty = empty_rows[table.fieldname] || [];
      for (const row of table.rows) {
        // The table's starting empty row takes the first row, as a person would fill it in.
        const child =
          take_empty_row(frm, table.fieldname, empty) ||
          frm.add_child(table.fieldname);
        for (const [fieldname, value] of row) {
          const item = {
            doc: child,
            fieldname,
            value,
            label: `${table_label} ${child.idx}: ${label(child.doctype, fieldname)}`,
          };
          asked.push(item);
          try {
            await frappe.model.set_value(
              child.doctype,
              child.name,
              fieldname,
              value,
            );
          } catch {
            item.failed = true;
          }
          await frappe.after_ajax();
        }
      }
      frm.refresh_field(table.fieldname);
    }

    report(frm, asked);
  }

  // The rows the new document starts with in each table (the empty row of a required one), with
  // what they hold, so filling the table can start in them rather than below them.
  function starting_rows(doc) {
    const rows = {};
    for (const [fieldname, value] of Object.entries(doc)) {
      if (Array.isArray(value)) {
        rows[fieldname] = value.map((row) => ({ row, held: contents(row) }));
      }
    }
    return rows;
  }

  // A starting row still in the table and still as it started, so not one the form's scripts
  // removed or filled in.
  function take_empty_row(frm, fieldname, empty) {
    while (empty.length) {
      const { row, held } = empty.shift();
      if ((frm.doc[fieldname] || []).includes(row) && contents(row) === held) {
        return row;
      }
    }
    return null;
  }

  // A row's values, without the grid's own state (__checked and so on) or its position.
  function contents(row) {
    return JSON.stringify(
      Object.entries(row).filter(
        ([key]) => !key.startsWith("__") && key !== "idx",
      ),
    );
  }

  // Tell the user the form was filled in, and which values its scripts changed or refused.
  function report(frm, asked) {
    const failed = asked
      .filter((item) => item.failed)
      .map((item) => item.label);
    const changed = asked.filter(
      (item) => !item.failed && !same(item.doc[item.fieldname], item.value),
    );
    const escape = (value) =>
      frappe.utils.escape_html(
        value === null || value === undefined ? "" : String(value),
      );

    let message = escape(
      __(
        "Filled in by your AI assistant. Nothing is saved yet: review the form, then save it.",
      ),
    );
    if (changed.length) {
      message += `<br>${escape(__("The form changed these values:"))}<ul>`;
      for (const item of changed) {
        message += `<li>${escape(item.label)}: ${escape(item.value)} → ${escape(item.doc[item.fieldname])}</li>`;
      }
      message += "</ul>";
    }
    if (failed.length) {
      message += `<br>${escape(__("These could not be filled in:"))} ${failed.map(escape).join(", ")}`;
    }
    frm.set_intro(message, changed.length || failed.length ? "yellow" : "blue");
  }

  function same(now, asked) {
    if (typeof asked === "number") {
      return Number(now) === asked;
    }
    return String(now ?? "") === String(asked ?? "");
  }

  function label(doctype, fieldname) {
    return __(frappe.meta.get_label(doctype, fieldname) || fieldname);
  }
})();
