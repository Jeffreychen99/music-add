"""A real terminal harness shared by menu integration tests."""

import os
import select
import struct
import subprocess
import sys
import time
from pathlib import Path


class TerminalMenu:
    def __init__(self, options, rows=24, columns=100):
        import fcntl
        import pty
        import termios

        self.master, slave = pty.openpty()
        fcntl.ioctl(slave, termios.TIOCSWINSZ, struct.pack("HHHH", rows, columns, 0, 0))
        code = f'from music_add.menu import choose; print("RESULT=" + choose({repr(options)}, str))'
        self.process = subprocess.Popen(
            [sys.executable, "-c", code],
            stdin=slave,
            stdout=slave,
            stderr=slave,
            cwd=str(Path(__file__).resolve().parents[1]),
        )
        os.close(slave)
        self.output = b""

    def __enter__(self):
        return self

    def send(self, data):
        os.write(self.master, data)

    def wait_for(self, token):
        deadline = time.monotonic() + 5
        while token not in self.output and time.monotonic() < deadline:
            if select.select([self.master], [], [], 0.1)[0]:
                try:
                    self.output += os.read(self.master, 8192)
                except OSError:
                    break
        if token not in self.output:
            raise AssertionError(f"Terminal did not show {token!r}: {self.output!r}")

    def __exit__(self, *exc):
        if self.process.poll() is None:
            self.process.kill()
        self.process.wait(timeout=5)
        os.close(self.master)
