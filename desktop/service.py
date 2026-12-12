"""Private desktop child: stdin ownership determines the service lifetime."""
from pathlib import Path
import sys
import threading

from origin_net_doctor.web import Workbench, make_server


def main():
    app = Workbench(Path(sys.argv[1]))
    server = make_server(app, 0)
    worker = threading.Thread(target=server.serve_forever, daemon=True)
    worker.start()
    print(f"http://127.0.0.1:{server.server_port}", flush=True)
    try:
        # Closing the parent window closes this pipe, including on a parent crash.
        sys.stdin.buffer.read()
    finally:
        server.shutdown()
        worker.join()
        server.server_close()
        app.close()


if __name__ == "__main__":
    main()
