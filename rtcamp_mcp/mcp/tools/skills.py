"""
Skill tools: read a guide. Guides are the Resource skills (see rtcamp_mcp/mcp/skills.py); the
server instructions list the ones each user gets, with when to use them. A guide split into parts
returns the parts it has, each with when to use it, for the AI to read only the ones it needs.

Clients such as Claude.ai and ChatGPT don't let the AI read MCP resources by itself, so this tool
is how it reaches a guide when it needs one.
"""

import frappe
from frappe import _

from rtcamp_mcp.mcp.access import may_use_planner
from rtcamp_mcp.mcp.registry import get_registry
from rtcamp_mcp.mcp.skills import RESOURCE, guide_parts
from rtcamp_mcp.mcp.tool import MCPTool, register


@register
class GetSkill(MCPTool):
    """Read one of the guides the server instructions list, before doing what it covers. A guide may
    list parts: read a part only when the request needs what it covers."""

    name = "get_skill"
    title = "Read a guide"

    def execute(self, slug: str) -> dict:
        """
        Args:
            slug: The guide's name, as the instructions list it, e.g. "search-records".
        """
        skills = get_registry().skills_for(set(frappe.get_roles()), may_use_planner())
        guides = {skill.slug: skill for skill in skills if skill.type == RESOURCE}
        guide = guides.get(slug)
        if not guide:
            listed = [name for name, skill in guides.items() if not skill.part_of]
            frappe.throw(
                _("There is no guide named {0}. The guides are: {1}.").format(slug, ", ".join(listed) or _("none"))
            )
        result = {"slug": guide.slug, "title": guide.title, "content": guide.content}
        if guide.part_of:
            result["part_of"] = guide.part_of
        if parts := guide_parts(skills, guide.slug):
            result["parts"] = [{"slug": part.slug, "description": part.description} for part in parts]
        return result
