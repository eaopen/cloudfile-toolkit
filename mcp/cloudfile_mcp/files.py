"""Read-only operations shared by the native Hub and the standalone adapter."""
from typing import Annotated, Literal
from urllib.parse import quote
from uuid import UUID

from pydantic import Field

from .content import extract

API = "/api/v2.1/cloudfile/"
MAX_BYTES = 4 * 1024 * 1024
Limit = Annotated[int, Field(ge=1, le=100)]
ObjectId = Annotated[str, Field(pattern=r"^[0-9a-f]{40}$")]


def file_path(value):
    if value != "/" and (not value.startswith("/") or
            any(p in {"", ".", ".."} for p in value[1:].split("/"))):
        raise ValueError("Expected an absolute canonical CloudFile path")
    if "\\" in value or any(ord(c) < 32 for c in value):
        raise ValueError("Invalid path")
    return value


class Files:
    def __init__(self, base, api, download, extract_content=extract):
        self.base = base
        self.api = api
        self.download = download
        self.extract_content = extract_content

    def tools(self):
        return (self.search_files, self.list_directory, self.get_status, self.read_version)

    def search_files(self, repo_id: UUID, query: str, path: str = "/", limit: Limit = 20, cursor: str = "") -> dict:
        """Search a readable library or shared subtree. Reuse next_cursor with the same query."""
        args = {"repo_id": str(repo_id), "path": file_path(path), "q": query, "limit": limit}
        if cursor:
            args["cursor"] = cursor
        return self.api(API + "search/", **args)[0]

    def list_directory(self, repo_id: UUID, path: str = "/", limit: Limit = 50, offset: int = 0) -> dict:
        """List one page of authorized children. Use the server's next_offset."""
        return self.api(API + "authorization/v1/directory-entries/", repo_id=str(repo_id),
                   path=file_path(path), limit=limit, offset=offset)[0]

    def get_status(self, repo_id: UUID, path: str, entry_type: Literal["file", "dir"] = "file") -> dict:
        """Read object version and direct/inherited protection. open_url opens the current file."""
        info, _ = self.api(API + "protection/v2/status/", repo_id=str(repo_id),
                      path=file_path(path), entry_type=entry_type)
        result = dict(info, instance=self.base(), repo_id=str(repo_id))
        if entry_type == "file":
            result["open_url"] = f"{self.base()}/lib/{repo_id}/file{quote(path, safe='/')}"
        return result

    def read_version(self, repo_id: UUID, path: str, object_id: ObjectId) -> dict:
        """Read pinned current text or mail (EML/MSG), including attachment names. Changed versions fail."""
        state = self.get_status(repo_id, path)
        if state.get("object_id") != object_id:
            raise ValueError("VERSION_CHANGED")
        if not state.get("native_repo"):
            raise ValueError("Scoped download requires a native repository")
        ticket, headers = self.api(f"/api2/repos/{repo_id}/file/", p=path)
        if headers.get("oid") != object_id:
            raise ValueError("VERSION_CHANGED or unversioned download ticket")
        raw = self.download(ticket)
        try:
            content = self.extract_content(path, raw)
        except Exception:
            raise ValueError("Unsupported or unreadable file content") from None
        return {**state, **content}
