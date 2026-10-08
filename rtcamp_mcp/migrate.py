"""
Any method that needs to executed on the migrate hooks should be declared here.

Ref:
    - https://docs.frappe.io/framework/user/en/python-api/hooks#migrate-hooks"
"""

from rtcamp_mcp.install import create_mcp_roles


def after_migrate():
    create_mcp_roles()
