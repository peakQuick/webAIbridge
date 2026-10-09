import re

MARKER_PREFIX = "=== WAB:"
END = "end"
DONE = "done"

FILE_WRITE = "file_write"
FILE_EDIT = "file_edit"
FILE_DELETE = "file_delete"
NOTE = "note"
ACTIONS = (FILE_WRITE, FILE_EDIT, FILE_DELETE, NOTE)
PATH_ACTIONS = (FILE_WRITE, FILE_EDIT, FILE_DELETE)

SEARCH_MARKER = "<<<<<<< SEARCH"
DIVIDER_MARKER = "======="
REPLACE_MARKER = ">>>>>>> REPLACE"

MARKER_RE = re.compile(r"^=== WAB:(?P<name>\w+)(?:\s+path=(?P<path>.+?))?\s*===$")
FENCE_RE = re.compile(r"^(?P<ticks>`{3,})[\w+-]*$")
