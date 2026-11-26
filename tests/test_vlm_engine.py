"""VLMEngine against a stub HTTP server: what an error may and may not say."""

import json
import threading
from http.server import BaseHTTPRequestHandler, HTTPServer

import pytest
from PIL import Image

from rewriteocr.core.models import PageHints
from rewriteocr.engines.base import EngineError
from rewriteocr.engines.llama_server import ServerState
from rewriteocr.engines.vlm_engine import VLMEngine
from rewriteocr.modelmgr.manifest import default_model, load_manifest

PAGE_TEXT = "Dear Dr. Okafor, your results are enclosed."


class _StubServer:
    """Stands in for LlamaServerManager: a ready server at a fixed URL."""

    state = ServerState.READY

    def __init__(self, base_url: str) -> None:
        self.base_url = base_url

    def is_alive(self) -> bool:
        return True


@pytest.fixture
def serve():
    servers = []

    def start(status: int, body: dict) -> VLMEngine:
        class Handler(BaseHTTPRequestHandler):
            def do_POST(self):
                self.rfile.read(int(self.headers["Content-Length"]))
                payload = json.dumps(body).encode()
                self.send_response(status)
                self.send_header("Content-Length", str(len(payload)))
                self.end_headers()
                self.wfile.write(payload)

            def log_message(self, *args):
                pass

        httpd = HTTPServer(("127.0.0.1", 0), Handler)
        threading.Thread(target=httpd.serve_forever, daemon=True).start()
        servers.append(httpd)
        stub = _StubServer(f"http://127.0.0.1:{httpd.server_port}")
        return VLMEngine(default_model(load_manifest()), stub)

    yield start
    for httpd in servers:
        httpd.shutdown()
        httpd.server_close()


def _page() -> Image.Image:
    return Image.new("L", (8, 8), 255)


def test_completion_text_is_returned(serve):
    engine = serve(200, {"choices": [{"message": {"content": f"  {PAGE_TEXT}\n"}}]})
    assert engine.extract_page(_page(), PageHints()).markdown == PAGE_TEXT


def test_http_error_names_status_and_type_but_not_the_body(serve):
    engine = serve(
        500, {"error": {"type": "server_error", "message": f"failed on: {PAGE_TEXT}"}}
    )
    with pytest.raises(EngineError) as raised:
        engine.extract_page(_page(), PageHints())
    message = str(raised.value)
    assert "500" in message and "server_error" in message
    assert PAGE_TEXT not in message


def test_unexpected_response_shape_does_not_quote_the_response(serve):
    engine = serve(200, {"content": PAGE_TEXT})
    with pytest.raises(EngineError) as raised:
        engine.extract_page(_page(), PageHints())
    assert PAGE_TEXT not in str(raised.value)
