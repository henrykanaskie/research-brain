"""A stand-in for research brain's server in the updater tests (tests/test_updates.py, tests/test_update_cut_short.py):
it serves a folder (api/heartbeat in it) on 127.0.0.1, which is all the updater asks of what it starts.

    python tests/web_standin.py PORT FOLDER

Not `python -m http.server`: that looks up the name of the address it is given (socket.getfqdn) before it listens,
and on GitHub's macOS machines that lookup takes 35 s (70 s for the machine's own name), longer than the tests wait
for research brain to answer. research brain's own server (uvicorn) looks nothing up and answers there in 0.6 s.
"""
import functools
import http.server
import socketserver
import sys


class Server(http.server.ThreadingHTTPServer):
    daemon_threads = True

    def server_bind(self):
        socketserver.TCPServer.server_bind(self)  # without the name lookup
        self.server_name, self.server_port = self.server_address[0], self.server_address[1]


if __name__ == "__main__":
    port, folder = int(sys.argv[1]), sys.argv[2]
    handler = functools.partial(http.server.SimpleHTTPRequestHandler, directory=folder)
    with Server(("127.0.0.1", port), handler) as httpd:
        httpd.serve_forever()
