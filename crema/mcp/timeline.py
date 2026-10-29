"""
Notes on a record's timeline, in Desk, of the changes the AI made to it: each says the change was
made through Crema, and gives its change ID, by which its row in the Crema Action Log is found and
undo_change undoes it.

A note is an Info comment by the user, which Frappe shows as "<user> <note>". Adding it doesn't
change the record's modified, so it never stops a confirmation or an undo, and get_document_history,
which reads only the comments people write, leaves it out of what the AI reads. A deleted record
takes its notes with it, so a delete leaves none.
"""

from frappe import _
from frappe.model.document import Document

from crema.mcp.log import current_call


def note_on_timeline(doc: Document, done: str) -> None:
    """Note on `doc`'s timeline what the AI did to it, `done`, such as "submitted this", with the
    ID of the change being made."""
    call = current_call()
    if call and call.confirmation:
        doc.add_comment("Info", _("{0} through Crema (AI), change {1}").format(done, call.confirmation))
    else:
        doc.add_comment("Info", _("{0} through Crema (AI)").format(done))
