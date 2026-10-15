"""
undo_change: reverting a change made through the AI assistant, when the user asks (see undo.py).

The tool that made the change says what undoing it does, from what it recorded at the time: its
undo_preview() and undo(). This tool finds the change, checks it is the user's and not undone yet,
and hands over to them. Like any change, the undo is previewed first and runs once the user
confirms it.
"""

from rtcamp_mcp.mcp.log import current_call
from rtcamp_mcp.mcp.tool import MCPTool, register
from rtcamp_mcp.mcp.undo import change_tool, find_change, mark_undone, undo_arguments


@register
class UndoChange(MCPTool):
    """Undo a change made through this assistant, when the user asks: give the change_id from that
    change's result. Undoing a create deletes the record, an update puts the old values back, a
    submit cancels the record, a cancel amends it into a new Draft, and a delete restores the
    Draft. It is refused if the record has changed since, or the user may not do what the undo
    does."""

    name = "undo_change"
    kind = "destructive"

    def execute(self, change_id: str) -> dict:
        """
        Args:
            change_id: The change_id in the result of the change to undo.
        """
        row = find_change(change_id, lock=True)
        undo = self._prepare(row)
        result = change_tool(row).undo(**undo)
        mark_undone(row)
        return {**result, "undone": True}

    def preview(self, change_id: str) -> dict:
        row = find_change(change_id)
        return change_tool(row).undo_preview(**self._prepare(row))

    def version(self, change_id: str) -> str | None:
        row = find_change(change_id)
        return change_tool(row).undo_version(**undo_arguments(row))

    def _prepare(self, row) -> dict:
        """The arguments of the change's undo, with the record it is about logged for this call."""
        undo = undo_arguments(row)
        if (call := current_call()) and isinstance(undo.get("doctype"), str):
            call.record = (undo["doctype"], undo.get("name"))
        return undo
