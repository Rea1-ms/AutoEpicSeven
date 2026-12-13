"""Opt-in loopback listener, deliberately separate from the public WebUI routes."""

import hmac
import json
import os
import re
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

from module.logger import logger
from module.webui.process_manager import ProcessManager
from module.webui.script_control import ScriptControl


class ControlHandler(BaseHTTPRequestHandler):
    timeout = 3

    def log_message(self, *args):
        # Never log request lines, payloads or credentials.
        pass

    def _reply(self, code, payload):
        data = json.dumps(payload).encode()
        self.send_response(code)
        self.send_header("Content-Type", "application/json")
        self.send_header("Cache-Control", "no-store")
        self.send_header("Content-Length", str(len(data)))
        self.end_headers()
        self.wfile.write(data)

    def do_POST(self):
        headers = self.headers
        auth = headers.get("Authorization", "")
        if (
            self.client_address[0] != "127.0.0.1"
            or headers.get_all("Host") != [f"127.0.0.1:{self.server.server_port}"]
            or any(
                k in headers
                for k in (
                    "Origin",
                    "Referer",
                    "Sec-Fetch-Site",
                    "Forwarded",
                    "X-Forwarded-For",
                    "Transfer-Encoding",
                )
            )
            or headers.get_all("Authorization") != [auth]
            or not auth.isascii()
            or not hmac.compare_digest(auth, self.server.authorization)
        ):
            return self._reply(403, {"state": "forbidden"})
        if self.path not in ("/v1/status", "/v1/stop", "/v1/restore"):
            return self._reply(404, {"state": "not_found"})
        try:
            length = int(headers.get("Content-Length", "0"))
            if (
                headers.get_all("Content-Length") != [str(length)]
                or not 0 < length <= 2048
                or headers.get_content_type() != "application/json"
            ):
                raise ValueError
            body = self.rfile.read(length)
            if len(body) != length:
                raise ValueError
            data = json.loads(body.decode())
        except (ValueError, RecursionError):
            return self._reply(400, {"state": "invalid_request"})
        try:
            result = self.server.control.dispatch(self.path[4:], data)
        except (OSError, RuntimeError, ValueError, EOFError):
            # Unknown state must never be interpreted as a retryable toggle.
            result = 503, {"state": "unknown", "device": "unknown"}
        self._reply(*result)


class ControlServer(ThreadingHTTPServer):
    allow_reuse_address = False

    def __init__(self, port, token):
        if not re.fullmatch("[0-9a-f]{64}", token):
            raise ValueError("invalid control token")
        self.authorization = "Bearer " + token
        self.control = ScriptControl()
        super().__init__(("127.0.0.1", port), ControlHandler)

    def handle_error(self, request, client_address):
        # A disconnected client can re-query with its original operation id.
        pass

    def start(self):
        threading.Thread(target=self.serve_forever, args=(0.05,), daemon=True).start()

    def stop(self):
        with ProcessManager.lifecycle:
            self.control.closed = True
        self.shutdown()
        self.server_close()


def start_control():
    port = os.getenv("AES_CONTROL_PORT")
    if not port:
        return None
    try:
        if not 1 <= int(port) <= 65535:
            raise ValueError
        server = ControlServer(int(port), os.getenv("AES_CONTROL_TOKEN", ""))
        server.start()
        return server
    except (ValueError, OSError):
        logger.warning("Local control disabled: check port and token settings")
        return None
