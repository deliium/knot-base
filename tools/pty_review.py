"""Synthetic PTY operator for the offline v1-06 demonstration.

This helper is test tooling only. It answers the exact challenge printed by the
trusted terminal gateway and never participates in production approval.
"""

from __future__ import annotations

import os
import pty
import re
import select
import sys
import time


def run(command: list[str], *, env: dict[str, str], timeout: float = 60.0) -> tuple[int, str]:
    pid, master = pty.fork()
    if pid == 0:
        try:
            os.execvpe(command[0], command, env)
        finally:
            os._exit(127)
    output = bytearray()
    challenge_sent = False
    accepted = 0
    final_sent = False
    status = 0
    reaped = False
    deadline = time.monotonic() + timeout
    try:
        while time.monotonic() < deadline:
            ready, _w, _x = select.select([master], [], [], 0.1)
            if ready:
                try:
                    chunk = os.read(master, 4096)
                except OSError:
                    break
                if not chunk:
                    break
                output.extend(chunk)
                text = output.decode("utf-8", errors="replace")
                match = re.search(r"challenge: ([0-9a-f]+)", text)
                if match and not challenge_sent:
                    os.write(master, (match.group(1) + "\n").encode())
                    challenge_sent = True
                prompts = text.count("type yes to accept:")
                while accepted < prompts:
                    os.write(master, b"yes\n")
                    accepted += 1
                if "type yes to continue:" in text and not final_sent:
                    os.write(master, b"yes\n")
                    final_sent = True
                recovery = re.search(r"type (finalize|rollback) to continue:", text)
                if recovery and not final_sent:
                    os.write(master, (recovery.group(1) + "\n").encode())
                    final_sent = True
            done, wait_status = os.waitpid(pid, os.WNOHANG)
            if done:
                status = wait_status
                reaped = True
                break
        else:
            os.kill(pid, 9)
            _done, status = os.waitpid(pid, 0)
    finally:
        os.close(master)
    if not reaped:
        _done, status = os.waitpid(pid, 0)
    try:
        code = os.waitstatus_to_exitcode(status)
    except ValueError:
        code = 1
    return code, output.decode("utf-8", errors="replace")


def main(argv: list[str]) -> int:
    if len(argv) < 2 or argv[1] != "--":
        print("usage: pty_review.py -- <command...>", file=sys.stderr)
        return 2
    code, output = run(argv[2:], env=dict(os.environ))
    sys.stdout.write(output)
    return code


if __name__ == "__main__":
    raise SystemExit(main(sys.argv))
