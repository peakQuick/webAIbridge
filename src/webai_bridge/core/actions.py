from dataclasses import dataclass


@dataclass(frozen=True)
class SearchReplace:
    search: str
    replace: str


@dataclass(frozen=True)
class FileWrite:
    path: str
    content: str


@dataclass(frozen=True)
class FileEdit:
    path: str
    edits: tuple[SearchReplace, ...]


@dataclass(frozen=True)
class FileDelete:
    path: str


@dataclass(frozen=True)
class Note:
    text: str


Action = FileWrite | FileEdit | FileDelete | Note
