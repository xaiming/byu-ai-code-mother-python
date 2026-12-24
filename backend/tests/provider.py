"""A loopback Chat Completions endpoint. Never forwards prompts to a provider."""

import json
from contextlib import contextmanager
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from threading import Thread


@contextmanager
def local_provider(stream_script=None, completion_script=None):
    requests = []

    class Handler(BaseHTTPRequestHandler):
        def do_POST(self):
            if (
                self.path != "/chat/completions"
                or self.headers["Authorization"] != "Bearer local-test-token"
            ):
                self.send_error(400)
                return
            payload = json.loads(self.rfile.read(int(self.headers["Content-Length"])))
            requests.append(payload)
            stream = payload.get("stream")
            self.send_response(200)
            self.send_header(
                "Content-Type", "text/event-stream" if stream else "application/json"
            )
            self.end_headers()

            def encode(text, finish):
                choice = {
                    "index": 0,
                    "finish_reason": finish,
                    "delta" if stream else "message": text
                    if isinstance(text, dict)
                    else {
                        "role": "assistant",
                        "content": text,
                    },
                }
                return json.dumps(
                    {
                        "id": "chatcmpl-local",
                        "model": payload["model"],
                        "object": "chat.completion.chunk"
                        if stream
                        else "chat.completion",
                        "created": 1700000000,
                        "choices": [choice],
                    }
                ).encode()

            if stream:
                frames = (
                    stream_script(len(requests))
                    if stream_script
                    else [("蓝", None), ("色", None), ("", "stop")]
                )
                for text, finish in frames:
                    self.wfile.write(b"data: " + encode(text, finish) + b"\n\n")
                    self.wfile.flush()
                self.wfile.write(b"data: [DONE]\n\n")
            else:
                answer = completion_script(payload) if completion_script else "已记住"
                self.wfile.write(encode(answer, "stop"))

    with ThreadingHTTPServer(("127.0.0.1", 0), Handler) as server:
        thread = Thread(target=server.serve_forever, daemon=True)
        thread.start()
        try:
            yield f"http://127.0.0.1:{server.server_port}", requests
        finally:
            server.shutdown()
            thread.join()
