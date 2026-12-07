"""Loopback-only producer intake adapter. Run with PORTAL_DSN set."""
import json, os
from http.server import BaseHTTPRequestHandler, HTTPServer
import psycopg
from portal import ingest_producer, PortalError

class Handler(BaseHTTPRequestHandler):
    server_version="PortalProducer/1"
    def do_POST(self):
        if self.path!="/producer/intake": self.send_error(404); return
        try:
            n=int(self.headers.get("Content-Length","0"))
            if n<=0 or n>3*1024*1024: raise PortalError("Request must be at most 3 MiB")
            auth=self.headers.get("Authorization","")
            if not auth.startswith("Bearer "): raise PortalError("Bearer credential required")
            data=json.loads(self.rfile.read(n))
            with psycopg.connect(os.environ["PORTAL_DSN"]) as db:
                result=ingest_producer(db,auth[7:],data)
            body=json.dumps(result).encode(); self.send_response(200); self.send_header("Content-Type","application/json"); self.send_header("Content-Length",str(len(body))); self.end_headers(); self.wfile.write(body)
        except PortalError as exc:
            body=json.dumps({"error":str(exc)}).encode(); self.send_response(exc.status); self.send_header("Content-Type","application/json"); self.send_header("Content-Length",str(len(body))); self.end_headers(); self.wfile.write(body)
        except Exception:
            body=b'{"error":"Producer intake failed"}'; self.send_response(400); self.send_header("Content-Type","application/json"); self.send_header("Content-Length",str(len(body))); self.end_headers(); self.wfile.write(body)
    def log_message(self,fmt,*args): pass

if __name__=="__main__":
    port=int(os.environ.get("PORTAL_PRODUCER_PORT","8766"))
    if os.environ.get("PORTAL_PRODUCER_BIND","127.0.0.1") not in ("127.0.0.1","::1","localhost"):
        raise SystemExit("Producer server may bind only to loopback")
    HTTPServer(("127.0.0.1",port),Handler).serve_forever()
