"""Print each flow of a recording, or of a file mitmdump saves, as one line of JSON: `method`, `url` and `is_replay`.

Runs in mitmproxy's own Python: `python -I flows.py [--growing] <file>`.
"""

import argparse
import importlib
import io
import json
from collections.abc import Iterator
from pathlib import Path


def rows(path: Path, *, growing: bool) -> Iterator[dict[str, str | None]]:
    """Read the flows of a file as it is now. A damaged file raises mitmproxy's `FlowReadException`.

    Args:
        path: the file.
        growing: mitmdump may still be writing the file. An error with every byte read is then a last flow that is
            incomplete, and is left out; an error before that is still raised.

    Yields:
        dict[str, str | None]: each flow's `method`, `url` and `is_replay`, in the file's order. A flow
            that is not HTTP has no method, and `tcp://<host>:<port>` of its server as its URL.
    """
    # imported by name, because the environment ty checks this file in does not hold mitmproxy
    reader = importlib.import_module("mitmproxy.io").FlowReader
    read_error = importlib.import_module("mitmproxy.exceptions").FlowReadException
    data = path.read_bytes()
    buffer = io.BytesIO(data)
    try:
        for flow in reader(buffer).stream():
            if flow.type == "http":
                yield {"method": flow.request.method, "url": flow.request.url, "is_replay": flow.is_replay}
            else:
                host, port = flow.server_conn.address
                yield {"method": None, "url": f"tcp://{host}:{port}", "is_replay": flow.is_replay}
    except read_error:
        if not growing or buffer.tell() < len(data):
            raise


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--growing", action="store_true")
    parser.add_argument("path", type=Path)
    arguments = parser.parse_args()
    for row in rows(arguments.path, growing=arguments.growing):
        print(json.dumps(row))
