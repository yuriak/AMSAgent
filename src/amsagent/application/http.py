"""Small standard-library HTTP adapter; all business operations use ApplicationService."""

import base64
import json
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import urlsplit

from ..preparation import PreparedRun
from .operations import operate, public
from .scheduler import Scheduler
from .storage import uid


def server_for(service, host="127.0.0.1", port=8000):
    class Handler(BaseHTTPRequestHandler):
        def log_message(self, *args):
            pass  # Request payloads and credentials are never ordinary access-log content.

        def reply(self, code, value):
            content = json.dumps(public(value)).encode()
            self.send_response(code)
            self.send_header("Content-Type", "application/json")
            self.send_header("Content-Length", str(len(content)))
            self.end_headers()
            self.wfile.write(content)

        def do_GET(self):
            parts = urlsplit(self.path).path.strip("/").split("/")
            try:
                if parts == ["health"]:
                    return self.reply(200, {"available": True})
                if len(parts) == 1:
                    value = operate(service, "list", {"entity": parts[0]})
                elif len(parts) == 2:
                    value = operate(service, "show", {"entity": parts[0], "id": parts[1]})
                elif len(parts) == 3 and parts[0] == "cases" and parts[2] == "context":
                    case = service.get("cases", parts[1])
                    prepared = PreparedRun.load(Path(case["prepared_path"]))
                    value = {"markdown": prepared.context.read(prepared.root)}
                elif len(parts) == 3 and parts[0] == "analyses" and parts[2] == "report":
                    value = operate(service, "report", {"id": parts[1]})
                else:
                    raise ValueError("Unknown route")
                self.reply(200, value)
            except (ValueError, OSError, KeyError):
                self.reply(400, {"error": "invalid_request_or_unavailable_artifact"})

        def do_POST(self):
            try:
                size = int(self.headers.get("Content-Length", "0"))
                if not 0 < size <= 128 * 1024 * 1024:
                    raise ValueError("Invalid body size")
                payload = json.loads(self.rfile.read(size))
                operation = urlsplit(self.path).path.removeprefix("/operations/")
                if operation == "import":
                    # JSON/base64 upload transport; never accepts arbitrary server paths.
                    paths = []
                    for item in payload["packages"]:
                        path = service.root / "imports" / ("upload-" + uid() + ".zip")
                        path.write_bytes(base64.b64decode(item["base64"], validate=True))
                        paths.append(path)
                    try:
                        result = operate(service, "import", {"paths": paths})
                    finally:
                        for path in paths:
                            path.unlink(missing_ok=True)
                else:
                    result = operate(service, operation, payload)
                self.reply(200, result)
            except Exception as exc:  # noqa: BLE001 -- safe HTTP error boundary
                code = (
                    "model_endpoint_unavailable"
                    if str(exc) == "model_endpoint_unavailable"
                    else "operation_failed"
                )
                self.reply(400, {"error": code})

    return ThreadingHTTPServer((host, port), Handler)


def serve(service, host="127.0.0.1", port=8000):
    with Scheduler(service, "server") as scheduler:
        server = server_for(service, host, port)
        server.timeout = 0.1
        try:
            while True:
                server.handle_request()
                scheduler.tick()
        finally:
            server.server_close()
