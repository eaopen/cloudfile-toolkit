"""Linux Hub worker: cap mail parsing before loading optional converters."""
import json
import resource
import sys

from .content import extract


def main():
    resource.setrlimit(resource.RLIMIT_CPU, (4, 4))
    resource.setrlimit(resource.RLIMIT_AS, (256 << 20, 256 << 20))
    resource.setrlimit(resource.RLIMIT_CORE, (0, 0))
    size = 4 << 20
    raw = sys.stdin.buffer.read(size + 1)
    if len(raw) > size or sys.argv[1] not in (".eml", ".msg"):
        raise ValueError("Unsupported input")
    json.dump(extract("file" + sys.argv[1], raw), sys.stdout)


if __name__ == "__main__":
    main()
