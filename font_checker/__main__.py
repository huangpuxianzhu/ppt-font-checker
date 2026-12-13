from __future__ import annotations
import argparse
import socket
import threading
import webbrowser
import uvicorn
from .server import create_app
from .paths import data_dir
from .runtime import write_connection, remove_connection


def main(argv=None):
    parser = argparse.ArgumentParser(description="PPT 字体检查与统一 · 本地离线工具")
    parser.add_argument("--port", type=int, default=0, help="本地端口，默认自动分配")
    parser.add_argument("--no-browser", action="store_true", help="启动后不自动打开浏览器")
    args = parser.parse_args(argv)
    config_dir = data_dir()
    app = create_app(config_dir / "preferences.json")
    listener = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
    listener.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
    listener.bind(("127.0.0.1", args.port))
    port = listener.getsockname()[1]
    server = uvicorn.Server(uvicorn.Config(app, host="127.0.0.1", port=port, log_level="warning", log_config=None))
    app.state.shutdown = lambda: setattr(server, "should_exit", True)
    if not args.no_browser:
        def open_when_ready():
            import time
            for _ in range(100):
                if server.started:
                    webbrowser.open(f"http://127.0.0.1:{port}")
                    return
                if server.should_exit:
                    return
                time.sleep(0.1)
        threading.Thread(target=open_when_ready, daemon=True).start()
    # A detached Windows bridge can have a legacy code page even on a UTF-8 host.
    print(f"PPT Font Checker: http://127.0.0.1:{port}", flush=True)
    write_connection(port, app.state.token)
    try:
        server.run(sockets=[listener])
    finally:
        remove_connection(app.state.token)
        listener.close()


if __name__ == "__main__":
    main()
