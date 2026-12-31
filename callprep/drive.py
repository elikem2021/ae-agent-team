"""Save the note as a Google Doc in one Drive folder. Files stay private to the owner."""
from . import note as notes
from .composio import NotConnected

FOLDER = "application/vnd.google-apps.folder"
DOC = "application/vnd.google-apps.document"


def _find(tools, name: str, mime: str, parent: str = "") -> str:
    safe = name.replace("\\", "\\\\").replace("'", "\\'")
    q = f"name = '{safe}' and mimeType = '{mime}' and trashed = false"
    if parent:
        q += f" and '{parent}' in parents"
    files = tools.run("GOOGLEDRIVE_FIND_FILE", {"q": q, "fields": "files(id,name)"}).get("files") or []
    return files[0]["id"] if files else ""


def _id(data: dict) -> str:
    for key in ("documentId", "document_id", "id", "file_id"):
        if data.get(key):
            return data[key]
    for value in data.values():
        if isinstance(value, dict) and (found := _id(value)):
            return found
    return ""


def save(tools, call: dict, markdown: str, cfg: dict) -> str:
    folder = _find(tools, cfg["apps"]["drive_folder"], FOLDER) or \
        _id(tools.run("GOOGLEDRIVE_CREATE_FOLDER", {"name": cfg["apps"]["drive_folder"]}))
    name = notes.title(call)
    doc = _find(tools, name, DOC, folder)  # a previous run may have saved it, then died
    if not doc:
        # The Doc shows its own title, so the first heading would repeat it.
        body = markdown.split("\n", 1)[1].lstrip()
        try:
            doc = _id(tools.run("GOOGLEDOCS_CREATE_DOCUMENT_MARKDOWN", {"title": name, "markdown_text": body}))
            if doc:
                tools.run("GOOGLEDRIVE_MOVE_FILE", {"file_id": doc, "add_parents": folder, "remove_parents": "root"})
        except NotConnected:
            # Google Docs isn't linked. Drive alone can still make a Doc, without formatting.
            doc = _id(tools.run("GOOGLEDRIVE_CREATE_FILE_FROM_TEXT", {
                "file_name": name, "text_content": notes.plain(body), "mime_type": DOC, "parent_id": folder}))
    if not doc:
        raise RuntimeError("Google returned no document id")
    return f"https://docs.google.com/document/d/{doc}/edit"
