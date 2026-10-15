"""
The tool the approval card calls when the user cancels a change (see rtcamp_mcp/mcp/card.py).

The AI never needs it: a token the user doesn't confirm expires on its own. Clients that support
MCP Apps offer it only to the card, and other clients don't show the card.
"""

from typing import ClassVar

from rtcamp_mcp.mcp.confirm import discard_confirmation
from rtcamp_mcp.mcp.tool import MCPTool, register


@register
class DiscardConfirmation(MCPTool):
    """Drop the confirmation_token of a preview the user cancelled, so the change can't be made with
    it. Only the approval card calls this."""

    name = "discard_confirmation"
    title = "Discard a confirmation"
    meta: ClassVar[dict] = {"ui": {"visibility": ["app"]}}

    def execute(self, confirmation_token: str) -> dict:
        """
        Args:
            confirmation_token: The token of the preview the user cancelled.
        """
        return {"discarded": discard_confirmation(confirmation_token)}
