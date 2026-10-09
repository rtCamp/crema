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

  // How each value the assistant gave is marked on the form, and named in the banner's key.
  const MARKS = {
    filled: {
      css: "mcp-prefill-filled",
      key: __("filled in by your assistant"),
    },
    changed: { css: "mcp-prefill-changed", key: __("changed by the form") },
    failed: { css: "mcp-prefill-failed", key: __("could not be filled in") },
  };
  const MARK_STYLE_ID = "mcp-prefill-marks";
  // The form whose fields are marked, for which record, and the marked elements.
  let marked = null;

  // Prefilled forms not saved yet, by their new document's temporary name, with the link's token.
  const unsaved = new Map();

  // When a prefilled form is saved, the desk renames its document to the record's name. Note it,
  // so the AI assistant can tell which record its link became (the prefill_status tool).
  $(document).on("rename", (event, doctype, old_name, new_name) => {
    const prefill = unsaved.get(old_name);
    if (prefill && prefill.doctype === doctype) {
      unsaved.delete(old_name);
      frappe
        .xcall("rtcamp_mcp.mcp.prefill.record_prefill_saved", {
          token: prefill.token,
          name: new_name,
        })
        .catch(() => {});
    }
  });

  // The desk reuses one form for every record of a DocType: once it shows another record, or this
  // one after it is saved under its new name, the marks no longer apply.
  $(document).on("form-refresh", (event, frm) => {
    if (marked && marked.frm === frm && frm.docname !== marked.docname) {
      unmark();
    }
  });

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
    unsaved.set(doc.name, { token, doctype: draft.doctype });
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
            table: table.fieldname,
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
    for (const item of asked) {
      item.state = item.failed
        ? "failed"
        : same(item.doc[item.fieldname], item.value)
          ? "filled"
          : "changed";
    }
    const failed = asked
      .filter((item) => item.state === "failed")
      .map((item) => item.label);
    const changed = asked.filter((item) => item.state === "changed");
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
    message += `<br>${key(asked)}`;
    frm.set_intro(message, changed.length || failed.length ? "yellow" : "blue");
    mark(frm, asked);
  }

  // The banner's key to the marks on the form, for the kinds of mark it has.
  function key(asked) {
    const states = new Set(asked.map((item) => item.state));
    return Object.entries(MARKS)
      .filter(([state]) => states.has(state))
      .map(
        ([, { css, key: meaning }]) =>
          `<span class="mcp-prefill-key ${css}"></span> ${frappe.utils.escape_html(meaning)}`,
      )
      .join(" &nbsp; ");
  }

  // Mark each field the assistant gave a value for, so the user can see what to review.
  function mark(frm, asked) {
    add_mark_style();
    unmark();
    const elements = [];
    for (const item of asked) {
      const element = field_element(frm, item);
      if (element) {
        element.addClass(MARKS[item.state].css);
        elements.push(element);
      }
    }
    marked = { frm, docname: frm.docname, elements };
  }

  function unmark() {
    const classes = Object.values(MARKS)
      .map((mark) => mark.css)
      .join(" ");
    for (const element of marked?.elements || []) {
      element.removeClass(classes);
    }
    marked = null;
  }

  // The field's control on the form, or for a row value its cell in the table, when shown.
  function field_element(frm, item) {
    if (!item.table) {
      return frm.fields_dict[item.fieldname]?.$wrapper || null;
    }
    const grid_row =
      frm.fields_dict[item.table]?.grid?.grid_rows_by_docname?.[item.doc.name];
    return grid_row?.columns?.[item.fieldname] || null;
  }

  function add_mark_style() {
    if (document.getElementById(MARK_STYLE_ID)) {
      return;
    }
    const colors = {
      filled: ["--bg-blue", "--blue-500"],
      changed: ["--bg-yellow", "--yellow-500"],
      failed: ["--bg-red", "--red-500"],
    };
    const style = document.createElement("style");
    style.id = MARK_STYLE_ID;
    style.textContent = Object.entries(colors)
      .map(([state, [background, accent]]) => {
        const css = MARKS[state].css;
        return `
          .frappe-control.${css} .form-control,
          .frappe-control.${css} .ql-editor,
          .grid-static-col.${css} {
            background-color: var(${background});
            box-shadow: inset 3px 0 0 var(${accent});
          }
          .frappe-control.${css} input[type="checkbox"] {
            outline: 2px solid var(${accent});
            outline-offset: 1px;
          }
          .mcp-prefill-key.${css} {
            background-color: var(${accent});
          }`;
      })
      .join("\n").concat(`
          .mcp-prefill-key {
            display: inline-block;
            width: 0.75em;
            height: 0.75em;
            border-radius: 2px;
            vertical-align: middle;
          }`);
    document.head.appendChild(style);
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
