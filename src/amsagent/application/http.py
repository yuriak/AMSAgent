"""Small standard-library HTTP adapter; all business operations use ApplicationService."""

import base64
import json
import mimetypes
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from importlib.resources import files
from urllib.parse import parse_qs, unquote, urlsplit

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

        def asset(self, route):
            relative = "index.html" if route == "/" else unquote(route).lstrip("/")
            if any(p in {"..", ".", ""} for p in relative.split("/")) or "\\" in relative:
                return self.reply(404, {"error": "not_found"})
            asset = files("amsagent").joinpath("resources", "web", relative)
            if not asset.is_file():
                return self.reply(404, {"error": "frontend_asset_unavailable"})
            content = asset.read_bytes()
            self.send_response(200)
            self.send_header(
                "Content-Type", mimetypes.guess_type(relative)[0] or "application/octet-stream"
            )
            self.send_header("Content-Length", str(len(content)))
            self.send_header("X-Content-Type-Options", "nosniff")
            self.send_header(
                "Cache-Control",
                "no-cache" if relative == "index.html" else "public, max-age=31536000, immutable",
            )
            self.end_headers()
            self.wfile.write(content)

        def do_GET(self):
            parts = urlsplit(self.path).path.strip("/").split("/")
            try:
                route = urlsplit(self.path).path
                if route == "/" or route.startswith("/assets/"):
                    return self.asset(route)
                if len(parts) == 3 and parts[0] == "analyses" and parts[2] == "source-download":
                    path = parse_qs(urlsplit(self.path).query).get("path", [""])[0]
                    content = service.workspace_bytes(parts[1], path)
                    self.send_response(200)
                    self.send_header("Content-Type", "application/octet-stream")
                    self.send_header("Content-Disposition", "attachment")
                    self.send_header("Content-Length", str(len(content)))
                    self.send_header("Cache-Control", "no-store")
                    self.end_headers()
                    self.wfile.write(content)
                    return
                if len(parts) == 3 and parts[0] == "analyses" and parts[2] == "annotation-export":
                    options = parse_qs(urlsplit(self.path).query, keep_blank_values=True)
                    if set(options) - {"format", "annotator_id"} or any(
                        len(v) != 1 for v in options.values()
                    ):
                        raise ValueError("Invalid export options")
                    format = options.get("format", ["csv"])[0]
                    content = service.annotation_download(
                        parts[1], options.get("annotator_id", [""])[0], format
                    )
                    self.send_response(200)
                    self.send_header(
                        "Content-Type",
                        ("text/csv" if format == "csv" else "application/x-ndjson")
                        + "; charset=utf-8",
                    )
                    self.send_header(
                        "Content-Disposition", f'attachment; filename="annotations.{format}"'
                    )
                    self.send_header("Content-Length", str(len(content)))
                    self.send_header("Cache-Control", "no-store")
                    self.send_header("X-Content-Type-Options", "nosniff")
                    self.end_headers()
                    self.wfile.write(content)
                    return
                if parts == ["management"]:
                    return self.reply(200, operate(service, "management", {}))
                if (
                    len(parts) == 3
                    and parts[2] == "management"
                    and parts[0] in {"cases", "analyses"}
                ):
                    operation = "case_management" if parts[0] == "cases" else "analysis_management"
                    return self.reply(200, operate(service, operation, {"id": parts[1]}))
                if parts == ["health"]:
                    return self.reply(200, {"available": True})
                if len(parts) == 1:
                    value = operate(service, "list", {"entity": parts[0]})
                elif len(parts) == 2:
                    value = operate(service, "show", {"entity": parts[0], "id": parts[1]})
                elif len(parts) == 3 and parts[0] == "cases" and parts[2] == "context":
                    case = service.get("cases", parts[1])
                    prepared = PreparedRun.load(service.paths.managed(case["prepared_path"]))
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
                    try:
                        for item in payload["packages"]:
                            path = service.root / "imports" / ("upload-" + uid() + ".zip")
                            paths.append(path)
                            path.write_bytes(base64.b64decode(item["base64"], validate=True))
                        result = operate(service, "import", {"paths": paths})
                    finally:
                        for path in paths:
                            path.unlink(missing_ok=True)
                else:
                    result = operate(service, operation, payload)
                self.reply(200, result)
            except Exception as exc:  # noqa: BLE001 -- safe HTTP error boundary
                code = (
                    str(exc)
                    if str(exc)
                    in {
                        "model_endpoint_unavailable",
                        "invalid_default_knowledge",
                        "analysis_not_retryable",
                        "annotation_changed_elsewhere",
                        "annotation_schema_changed",
                        "invalid_annotation_response",
                        "invalid_annotator_id",
                    }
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
