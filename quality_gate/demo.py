"""In-memory equipment inventory API for testing; local development only."""
from http.server import BaseHTTPRequestHandler, HTTPServer, ThreadingHTTPServer
from urllib.parse import urlsplit
import argparse
import json
import threading


class Inventory:
    def __init__(self):
        self.items = {}
        self.next_id = 1
        self.lock = threading.Lock()


class Handler(BaseHTTPRequestHandler):
    def log_message(self, format, *args):
        pass

    def send_json(self, status, body=None):
        payload = b"" if body is None else json.dumps(body).encode("utf-8")
        self.send_response(status)
        if payload:
            self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(payload)))
        self.end_headers()
        if payload:
            self.wfile.write(payload)

    def do_GET(self):
        path = urlsplit(self.path).path
        if path == "/health":
            return self.send_json(200, {"status": "ok"})
        inventory = self.server.inventory
        with inventory.lock:
            if path == "/items":
                return self.send_json(200, {"items": list(inventory.items.values())})
            if path.startswith("/items/"):
                item = inventory.items.get(path.rsplit("/", 1)[-1])
                if item is not None:
                    return self.send_json(200, item)
        return self.send_json(404, {"error": "not_found"})

    def do_POST(self):
        if urlsplit(self.path).path != "/items":
            return self.send_json(404, {"error": "not_found"})
        try:
            length = int(self.headers.get("Content-Length", "0"))
            if not 0 < length <= 8192:
                raise ValueError("invalid length")
            body = json.loads(self.rfile.read(length))
        except (ValueError, UnicodeError):
            return self.send_json(400, {"error": "invalid_json"})
        if not isinstance(body, dict) or not isinstance(body.get("sku"), str) or not body["sku"].strip() or type(body.get("quantity")) is not int or body["quantity"] < 0:
            return self.send_json(422, {"error": "validation_failed"})
        inventory = self.server.inventory
        with inventory.lock:
            sku = body["sku"].strip()
            if any(item["sku"] == sku for item in inventory.items.values()):
                return self.send_json(409, {"error": "duplicate_sku"})
            item_id = str(inventory.next_id)
            inventory.next_id += 1
            item = {"id": item_id, "sku": sku, "quantity": body["quantity"]}
            inventory.items[item_id] = item
            return self.send_json(201, item)

    def do_DELETE(self):
        path = urlsplit(self.path).path
        if not path.startswith("/items/"):
            return self.send_json(404, {"error": "not_found"})
        inventory = self.server.inventory
        with inventory.lock:
            removed = inventory.items.pop(path.rsplit("/", 1)[-1], None)
        return self.send_json(204) if removed else self.send_json(404, {"error": "not_found"})


def create_server(port=0):
    server = ThreadingHTTPServer(("127.0.0.1", port), Handler)
    server.inventory = Inventory()
    return server


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--port", type=int, default=8000)
    args = parser.parse_args()
    with create_server(args.port) as server:
        print(f"Demo API running at http://127.0.0.1:{server.server_port}", flush=True)
        try:
            server.serve_forever()
        except KeyboardInterrupt:
            pass


if __name__ == "__main__":
    main()
