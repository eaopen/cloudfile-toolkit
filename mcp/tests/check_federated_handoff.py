"""Read-only acceptance using the installed skill, two known sources and expected body markers."""
import argparse
import json
from pathlib import Path
import subprocess
import sys
import sysconfig
from urllib.parse import quote


def main():
    cli = argparse.ArgumentParser(description=__doc__)
    cli.add_argument("connections", type=Path)
    cli.add_argument("--case", action="append", nargs=3, metavar=("INSTANCE", "RESOURCE", "MARKER"), required=True)
    cli.add_argument("--query", required=True)
    cli.add_argument("--path", required=True)
    args = cli.parse_args()
    if len(args.case) != 2 or any(len(set(column)) != 2 for column in zip(*args.case)):
        cli.error("Provide two distinct instances, resources and expected markers")
    skill = Path(sysconfig.get_path("data"), "share/cloudfile-mcp/skills/cloudfile-files/scripts/handoff.py")

    def invoke(*flags):
        output = subprocess.check_output([sys.executable, str(skill), "--connections", str(args.connections), *flags])
        return json.loads(output)

    rows = {}
    after = ""
    while True:
        page = invoke("--after", after)
        rows.update((r["resourceId"], r) for r in page["resources"])
        after = page["nextCursor"]
        if not after:
            break
    names = {rows[rid]["name"] for _, rid, _ in args.case}
    assert len(names) == 1, "Expected same-name libraries"
    for instance, rid, marker in args.case:
        row = rows[rid]
        assert row["instanceId"] == instance
        source = ["--resource", rid, "--instance", instance, "--root", args.path.rpartition("/")[0] or "/",
                  "--query", args.query]
        hits = invoke(*source)["results"]["data"]
        assert any(hit["path"] == args.path for hit in hits)
        out = invoke(*source, "--path", args.path)
        citation = out["citation"]
        assert marker in out["file"]["text"]
        assert (citation["instanceId"], citation["resourceId"], citation["repoId"]) == (instance, rid, row["repoId"])
        expected_url = row["fileMcpUrl"].removesuffix("/mcp") + "/lib/" + row["repoId"] + "/file" + quote(args.path)
        assert citation["openUrl"] == expected_url and citation["objectId"] == out["file"]["object_id"]
        print(f"{instance}: verified source, search hit, body marker and original citation")


if __name__ == "__main__":
    main()
