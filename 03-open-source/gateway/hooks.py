"""Lambda MicroVM image hooks for the tools image: /ready and /validate answer 200 once agentgateway is ready.

Only the MicroVM platform calls port 9000 (tokens never include it). Paths and status codes: "MicroVM images" >
"MicroVM image build hooks" (https://docs.aws.amazon.com/lambda/latest/dg/microvms-images.html). Readiness is
agentgateway's own endpoint (readinessAddr in config.yaml). Other platforms do not need this file.
"""

import urllib.request
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

READY = "http://127.0.0.1:15021/healthz/ready"


def gateway_ready() -> bool:
    try:
        with urllib.request.urlopen(READY, timeout=2) as response:
            return response.status == 200
    except OSError:
        return False


class Hooks(BaseHTTPRequestHandler):
    def _answer(self) -> None:
        ok = not self.path.endswith(("/ready", "/validate")) or gateway_ready()
        self.send_response(200 if ok else 503)  # 503 at once: the platform retries until its timeout
        self.end_headers()

    do_GET = do_POST = _answer

    def log_message(self, *args) -> None:  # one line per platform poll is noise
        pass


if __name__ == "__main__":
    ThreadingHTTPServer(("0.0.0.0", 9000), Hooks).serve_forever()
