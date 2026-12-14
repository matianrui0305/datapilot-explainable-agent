"""DataPilot 前端静态服务（带 /api 反向代理与正确的缓存策略）

- /api/*、/health   -> 转发到后端（默认 127.0.0.1:8020），前端可用相对路径
- index.html / .html -> Cache-Control: no-store（强制每次都取新的）
- 带内容哈希的 assets -> Cache-Control: immutable, 一年
- 其他文件           -> no-cache（允许缓存但必须回源校验）

用法：python serve.py [port] [directory] [backend_host:port]
"""
import hashlib
import os
import sys
from functools import partial
from http.client import HTTPConnection
from http.server import SimpleHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

PORT = int(sys.argv[1]) if len(sys.argv) > 1 else 5173
ROOT = Path(sys.argv[2]) if len(sys.argv) > 2 else (Path(__file__).resolve().parent / "frontend" / "dist")
BACKEND = sys.argv[3] if len(sys.argv) > 3 else os.getenv("DATAPILOT_BACKEND", "127.0.0.1:8020")
BACKEND_HOST, _, BACKEND_PORT = BACKEND.rpartition(":")
BACKEND_PORT = int(BACKEND_PORT or 8020)
PROXY_PREFIXES = ("/api/", "/health")


class Handler(SimpleHTTPRequestHandler):
    def _is_proxy(self) -> bool:
        return self.path.startswith(PROXY_PREFIXES) or self.path == "/api"

    def _proxy(self) -> None:
        length = int(self.headers.get("Content-Length") or 0)
        body = self.rfile.read(length) if length else None
        headers = {k: v for k, v in self.headers.items() if k.lower() not in ("host", "connection")}
        headers["Host"] = f"{BACKEND_HOST}:{BACKEND_PORT}"
        conn = HTTPConnection(BACKEND_HOST, BACKEND_PORT, timeout=900)
        try:
            conn.request(self.command, self.path, body=body, headers=headers)
            response = conn.getresponse()
            data = response.read()
            self.send_response(response.status)
            for key, value in response.getheaders():
                if key.lower() in ("transfer-encoding", "connection", "content-length"):
                    continue
                self.send_header(key, value)
            self.send_header("Content-Length", str(len(data)))
            self.end_headers()
            if self.command != "HEAD":
                self.wfile.write(data)
        except Exception as exc:  # noqa: BLE001
            payload = str(exc).encode("utf-8")
            self.send_response(502)
            self.send_header("Content-Type", "text/plain; charset=utf-8")
            self.send_header("Content-Length", str(len(payload) + 20))
            self.end_headers()
            self.wfile.write(b"backend unavailable: " + payload)
        finally:
            conn.close()

    def do_GET(self):  # noqa: N802
        if self._is_proxy():
            return self._proxy()
        return super().do_GET()

    def do_HEAD(self):  # noqa: N802
        if self._is_proxy():
            return self._proxy()
        return super().do_HEAD()

    def do_POST(self):  # noqa: N802
        if self._is_proxy():
            return self._proxy()
        self.send_error(405)

    def do_PUT(self):  # noqa: N802
        if self._is_proxy():
            return self._proxy()
        self.send_error(405)

    def do_DELETE(self):  # noqa: N802
        if self._is_proxy():
            return self._proxy()
        self.send_error(405)

    def do_PATCH(self):  # noqa: N802
        if self._is_proxy():
            return self._proxy()
        self.send_error(405)

    def do_OPTIONS(self):  # noqa: N802
        if self._is_proxy():
            return self._proxy()
        self.send_error(405)

    def end_headers(self):
        path = self.path.split("?", 1)[0].lower()
        if path.endswith((".html", "/")) or "." not in Path(path).name:
            self.send_header("Cache-Control", "no-store, must-revalidate")
            self.send_header("Pragma", "no-cache")
        elif "/assets/" in path:
            self.send_header("Cache-Control", "public, max-age=31536000, immutable")
        else:
            self.send_header("Cache-Control", "no-cache")
        super().end_headers()

    def send_head(self):
        # SPA 回退：无扩展名的路径统一回 index.html
        p = self.translate_path(self.path)
        if not os.path.exists(p) and not os.path.isdir(p) and "." not in Path(self.path.split("?")[0]).name:
            self.path = "/index.html"
        return super().send_head()

    def log_message(self, fmt, *args):
        if os.getenv("SERVE_VERBOSE") == "1":
            super().log_message(fmt, *args)


def main():
    if not (ROOT / "index.html").exists():
        print(f"[错误] 找不到 {ROOT / 'index.html'}", flush=True)
        print("       请先在前端目录执行 npm run build", flush=True)
        return 1
    index = (ROOT / "index.html").read_bytes()
    digest = hashlib.sha256(index).hexdigest()[:12]
    handler = partial(Handler, directory=str(ROOT))
    with ThreadingHTTPServer(("127.0.0.1", PORT), handler) as httpd:
        print(f"DataPilot 前端已启动", flush=True)
        print(f"  地址: http://localhost:{PORT}", flush=True)
        print(f"  目录: {ROOT}", flush=True)
        print(f"  /api 转发: http://{BACKEND_HOST}:{BACKEND_PORT}", flush=True)
        print(f"  index.html 指纹: {digest}  (若页面对不上，说明浏览器缓存未清)", flush=True)
        print("  Ctrl+C 停止", flush=True)
        try:
            httpd.serve_forever()
        except KeyboardInterrupt:
            print("\n已停止", flush=True)
    return 0


if __name__ == "__main__":
    sys.exit(main())
