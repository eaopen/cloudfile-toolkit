"""Discover a library, search it, then read an explicitly selected search hit."""
import argparse
import asyncio
from contextlib import asynccontextmanager
import json
import os
from pathlib import Path
from urllib.parse import quote
from uuid import UUID

import httpx
from mcp import ClientSession
from mcp.client.streamable_http import streamable_http_client

from cloudfile_mcp.server import trusted_url


@asynccontextmanager
async def connect(binding):
    url = binding["url"]
    trusted_url(url)
    async with httpx.AsyncClient(headers={"Authorization": "Bearer " + os.environ[binding["token_env"]]},
                                 follow_redirects=False, trust_env=False, timeout=30) as client:
        async with streamable_http_client(url, http_client=client) as (r, w, _), ClientSession(r, w) as session:
            await session.initialize()
            yield session


async def call(session, tool, arguments):
    result = await session.call_tool(tool, arguments)
    if result.isError:
        raise ValueError(f"{tool} failed: {result.content[0].text}")
    return json.loads(result.content[0].text)


async def run(config, args):
    async with connect(config["directory"]) as directory:
        if not args.resource:
            return await call(directory, "list_sources", {"after": args.after, "limit": 100})
        source = await call(directory, "resolve_source", {"resourceId": str(args.resource)})
    if source.get("resourceId") != str(args.resource) or source.get("type") != "cloudfile":
        raise ValueError("Expected the selected CloudFile resource")
    if args.instance and source["instanceId"] != args.instance:
        raise ValueError("Resource no longer belongs to the selected instance")
    binding = config["instances"].get(source["instanceId"])
    if not binding or not source.get("fileMcpUrl") or binding["url"] != source["fileMcpUrl"]:
        raise ValueError("No authorized connection matches this instance and endpoint")
    required = {"search_files"} if not args.path else {"search_files", "get_status", "read_version"}
    if not required.issubset(source.get("fileMcpTools", [])):
        raise ValueError("Instance does not advertise the required tools")
    repo = str(UUID(source["repoId"]))
    base = binding["url"].removesuffix("/mcp")
    async with connect(binding) as files:
        available = {t.name for t in (await files.list_tools()).tools}
        if not required.issubset(available):
            raise ValueError("Connected instance does not provide the required tools")
        hits = await call(files, "search_files", {"repo_id": repo, "query": args.query,
                          "path": args.root, "cursor": args.cursor})
        if not args.path:
            return {"source": source, "results": hits}
        if not any(hit["path"] == args.path and hit["type"] == "file" for hit in hits["data"]):
            raise ValueError("Select an exact file path from the requested results page")
        target = {"repo_id": repo, "path": args.path}
        state = await call(files, "get_status", target)
        read = await call(files, "read_version", {**target, "object_id": state["object_id"]})
        url = f"{base}/lib/{repo}/file{quote(args.path, safe='/')}"
        for record in (state, read):
            if (record.get("instance"), record.get("repo_id"), record.get("path"),
                    record.get("object_id"), record.get("open_url")) != (
                    base, repo, args.path, state["object_id"], url):
                raise ValueError("Returned citation does not match the selected file")
        return {"citation": {"instanceId": source["instanceId"], "resourceId": source["resourceId"],
                             "repoId": repo, "path": args.path, "objectId": state["object_id"],
                             "openUrl": url}, "file": read}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--connections", type=Path, required=True)
    parser.add_argument("--after", default="")
    parser.add_argument("--resource", type=UUID)
    parser.add_argument("--instance", help="Pin the instance selected from the directory")
    parser.add_argument("--query")
    parser.add_argument("--root", default="/")
    parser.add_argument("--cursor", default="")
    parser.add_argument("--path")
    args = parser.parse_args()
    if bool(args.resource) != bool(args.query) or args.path and not args.resource:
        parser.error("Search requires --resource and --query; read additionally requires --path")
    print(json.dumps(asyncio.run(run(json.loads(args.connections.read_text()), args)),
                     ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()
