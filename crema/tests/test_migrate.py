"""What every migrate does to a site (crema/migrate.py): here, the indexes it adds."""

import frappe
from frappe.tests import IntegrationTestCase
from frappe.utils import get_table_name

from crema.migrate import INDEX_TO_ADD, migrate_indexes


class TestMigrate(IntegrationTestCase):
    def test_every_index_crema_needs_is_on_its_table_after_a_migrate(self):
        # Twice: a migrate finds the indexes there already and leaves them.
        migrate_indexes()
        migrate_indexes()
        for doctype, fields in INDEX_TO_ADD.items():
            for field in fields:
                columns = [field] if isinstance(field, str) else field
                name = frappe.db.get_index_name(columns)
                with self.subTest(doctype=doctype, index=name):
                    self.assertTrue(frappe.db.has_index(get_table_name(doctype), name))
