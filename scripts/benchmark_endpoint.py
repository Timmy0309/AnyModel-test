"""Temporary authenticated HTTP endpoint; stops when SSH stdin closes."""
import argparse
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
import secrets
import sys
import ssl
import threading
import time


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--token-file", required=True)
    parser.add_argument("--port", type=int, default=18081)
    parser.add_argument("--cert")
    parser.add_argument("--key")
    parser.add_argument("--duration", type=int)
    args = parser.parse_args()
    token = Path(args.token_file).read_text().strip()
    block = secrets.token_bytes(65536)
    context = None
    if args.cert:
        context = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
        context.load_cert_chain(args.cert, args.key)

    class Handler(BaseHTTPRequestHandler):
        protocol_version = "HTTP/1.1"

        def setup(self):
            self.request.settimeout(15)
            if context:
                self.request = context.wrap_socket(self.request, server_side=True)
            super().setup()
        def log_message(self, *args):
            pass

        def do_GET(self):
            if not secrets.compare_digest(self.headers.get("Authorization", ""), "Bearer " + token):
                self.send_error(403)
                return
            size = 4 * 1024 * 1024 if self.path == "/download" else 1
            self.send_response(200)
            self.send_header("Content-Length", str(size))
            self.end_headers()
            try:
                while size:
                    data = block[:min(size, len(block))]
                    self.wfile.write(data)
                    size -= len(data)
            except (BrokenPipeError, ConnectionResetError):
                pass

        def do_POST(self):
            if not secrets.compare_digest(self.headers.get("Authorization", ""), "Bearer " + token):
                self.send_error(403)
                return
            size = int(self.headers.get("Content-Length", "0"))
            if not 0 < size <= 4 * 1024 * 1024:
                self.send_error(400)
                return
            while size:
                chunk = self.rfile.read(min(size, 65536))
                if not chunk:
                    return
                size -= len(chunk)
            self.send_response(200)
            self.send_header("Content-Length", "0")
            self.end_headers()

    server = ThreadingHTTPServer(("0.0.0.0", args.port), Handler)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    print("READY", flush=True)
    if args.duration:
        time.sleep(args.duration)
    else:
        sys.stdin.buffer.read()
    server.shutdown()
    server.server_close()


if __name__ == "__main__":
    main()
