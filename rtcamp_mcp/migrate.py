"""
Any method that needs to executed on the migrate hooks should be declared here.

Ref:
    - https://docs.frappe.io/framework/user/en/python-api/hooks#migrate-hooks"
"""

from rtcamp_mcp.install import create_mcp_roles, create_mcp_settings
from rtcamp_mcp.mcp.registry import bump_registry_version
from rtcamp_mcp.mcp.skills import sync_standard_skills


def after_migrate():
    create_mcp_roles()
    # Settings added since the site installed the app start with their defaults.
    create_mcp_settings()
    sync_standard_skills()
    # Apps, their tools and their skills may have changed: have every worker load them again.
    bump_registry_version()
