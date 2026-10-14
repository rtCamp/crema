"""
Skill tools: read a guide. Guides are the Resource skills (see rtcamp_mcp/mcp/skills.py); the
server instructions list the ones each user gets, with when to use them.

Clients such as Claude.ai and ChatGPT don't let the AI read MCP resources by itself, so this tool
is how it reaches a guide when it needs one.
"""

import frappe
from frappe import _

from rtcamp_mcp.mcp.registry import get_registry
from rtcamp_mcp.mcp.skills import RESOURCE
from rtcamp_mcp.mcp.tool import MCPTool, register


@register
class GetSkill(MCPTool):
    """Read one of the guides the server instructions list, before doing what it covers.

    A guide holds the ERP's own rules and steps for a kind of request, beyond what the other
    tools' descriptions say.
    """

    name = "get_skill"
    title = "Read a guide"

    def execute(self, slug: str) -> dict:
        """
        Args:
            slug: The guide's name, as the instructions list it, e.g. "search-records".
        """
        roles = set(frappe.get_roles())
        guides = {
            skill.slug: skill for skill in get_registry().skills if skill.type == RESOURCE and skill.visible_to(roles)
        }
        guide = guides.get(slug)
        if not guide:
            frappe.throw(
                _("There is no guide named {0}. The guides are: {1}.").format(slug, ", ".join(guides) or _("none"))
            )
        return {"slug": guide.slug, "title": guide.title, "content": guide.content}
