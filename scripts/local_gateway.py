"""Optional development server for the exact static frontend and /api proxy.
Docker uses Nginx instead. This helper binds only to loopback.
"""
from functools import partial
from http.server import SimpleHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
import mimetypes
import urllib.request
import urllib.error
import os

mimetypes.add_type("application/javascript", ".mjs")

class Handler(SimpleHTTPRequestHandler):
    def log_message(self, *args):
        pass

    def do_GET(self):
        if self.path == '/frontend-health':
            self.send_response(200); self.end_headers(); self.wfile.write(b'OK'); return
        if self.path.startswith('/api/'):
            self._proxy('GET')
            return
        return super().do_GET()

    def do_POST(self):
        # Explorer questions are POST bodies. log_message is a no-op, so the text is not written.
        if self.path.startswith('/api/explorer/') or self.path.startswith('/api/rag/'):
            self._proxy('POST')
            return
        self.send_error(405, 'Method not allowed')

    def _proxy(self, method):
        # Fixed backend origin. Quarantine and corrections have no HTTP route.
        length = int(self.headers.get('Content-Length', '0') or '0')
        payload = self.rfile.read(length) if method == 'POST' else None
        url = os.getenv('BACKEND_URL','http://127.0.0.1:8000') + self.path[4:]
        request = urllib.request.Request(url, data=payload, method=method)
        if payload is not None:
            request.add_header('Content-Type', self.headers.get('Content-Type', 'application/json'))
        timeout = 180 if self.path.startswith('/api/explorer/') or self.path.startswith('/api/rag/') else 10
        try:
            with urllib.request.urlopen(request, timeout=timeout) as response:
                body = response.read()
                self.send_response(response.status)
                self.send_header('Content-Type', 'application/json')
                self.end_headers()
                self.wfile.write(body)
        except urllib.error.HTTPError as error:
            self.send_response(error.code)
            self.end_headers()
            self.wfile.write(error.read())
        except OSError:
            self.send_error(503, 'Backend unavailable')

if __name__ == '__main__':
    directory=Path(__file__).resolve().parents[1]/'frontend'
    port=int(os.getenv('FRONTEND_PORT','8680'))
    print(f'S-Card development frontend: http://127.0.0.1:{port}',flush=True)
    ThreadingHTTPServer(('127.0.0.1',port),partial(Handler,directory=str(directory))).serve_forever()
