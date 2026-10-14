"""
Any method that needs to executed on the migrate hooks should be declared here.

Ref:
    - https://docs.frappe.io/framework/user/en/python-api/hooks#migrate-hooks"
"""

from rtcamp_mcp.install import create_mcp_roles
from rtcamp_mcp.mcp.registry import bump_registry_version


def after_migrate():
    create_mcp_roles()
    # Apps and their tools may have changed: have every worker load the tools again.
    bump_registry_version()
