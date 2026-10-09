import pyperclip


class ClipboardError(Exception):
    pass


def copy(text: str) -> None:
    try:
        pyperclip.copy(text)
    except pyperclip.PyperclipException as e:
        raise ClipboardError(f"Cannot access the clipboard: {e}") from None


def paste() -> str:
    try:
        return pyperclip.paste()
    except pyperclip.PyperclipException as e:
        raise ClipboardError(f"Cannot access the clipboard: {e}") from None
