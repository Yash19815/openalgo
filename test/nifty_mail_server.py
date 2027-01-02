"""A mail server on this computer whose answer to each step a test can set."""

import contextlib
import socketserver
import threading

#: Answers that are no line of text: hang up, or say nothing at all.
HANGS_UP, SAYS_NOTHING = object(), object()

ACCEPTS = {
    "CONNECT": "220 ready",
    "EHLO": "250-local\r\n250 AUTH PLAIN",
    "AUTH": "235 accepted",
    "MAIL": "250 ok",
    "RCPT": "250 ok",
    "RSET": "250 ok",
    "DATA": "354 go on",
    "MESSAGE": "250 accepted",
    "QUIT": "221 bye",
}


class MailServer(socketserver.ThreadingTCPServer):
    """``answers`` holds what differs from ``ACCEPTS``, by step."""

    allow_reuse_address = daemon_threads = True

    class Handler(socketserver.StreamRequestHandler):
        def handle(self):
            self.server.connections += 1
            with contextlib.suppress(OSError):
                if not self.say("CONNECT"):
                    return
                for line in self.rfile:
                    step = line.split()[0].decode().upper()
                    if step == "EHLO":
                        self.server.names.append(line.split()[1].decode())
                    if not self.say(step) or step == "QUIT":
                        return
                    if step == "DATA" and self.answer("DATA").startswith("354"):
                        body = b"".join(iter(self.rfile.readline, b".\r\n"))
                        self.server.received.append(body.decode())
                        if not self.say("MESSAGE"):
                            return

        def answer(self, step):
            return self.server.answers.get(step, ACCEPTS[step])

        def say(self, step):
            answer = self.answer(step)
            if answer is SAYS_NOTHING:
                self.server.closing.wait(60)
            if answer in (HANGS_UP, SAYS_NOTHING):
                return False
            self.wfile.write(answer.encode() + b"\r\n")
            return True

    def __init__(self):
        super().__init__(("127.0.0.1", 0), self.Handler)
        self.answers, self.received, self.names, self.connections = {}, [], [], 0
        self.closing = threading.Event()

    @property
    def port(self):
        return self.server_address[1]

    def __enter__(self):
        threading.Thread(target=self.serve_forever, daemon=True).start()
        return self

    def __exit__(self, *_exception):
        self.closing.set()
        self.shutdown()
        self.server_close()
