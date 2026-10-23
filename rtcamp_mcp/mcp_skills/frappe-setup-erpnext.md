---
title: ERPNext in a setup plan
type: resource
description: Use when the site runs ERPNext, for its settings pages, masters and trees, the accounting and HR records the tools make, and what is done by hand.
roles: [Crema Planner]
part_of: frappe-setup-planner
---
- Settings pages: Selling Settings, Buying Settings, Stock Settings, Accounts Settings and Manufacturing Settings, and with Frappe HR, HR Settings and Payroll Settings.
- Masters: Item Group, Customer Group, Supplier Group, Territory, UOM, Warehouse, Price List, Payment Terms Template, Mode of Payment, Department and Designation.
- Trees: Customer Group, Supplier Group, Territory, Item Group, Warehouse, Account, Cost Center and Department. A link to one takes a record that isn't a group: a Customer's customer_group can't be "All Customer Groups".
- Records the tools make are Change steps, in accounting and HR too, such as a Fiscal Year, Mode of Payment, Sales Taxes and Charges Template or Shift Type.
- Done by hand: opening balances (Opening Invoice Creation Tool, or a Journal Entry whose Entry Type is Opening Entry) and a chart of accounts brought from another system (Chart of Accounts Importer).
- Its areas of the business, to group sections by: Selling, Buying, Stock, Accounts and Manufacturing.
