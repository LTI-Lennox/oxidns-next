# SPDX-License-Identifier: GPL-3.0-or-later

"""Run the independent DNS and MCP processes in the default Docker container."""

import os
import secrets
import signal
import subprocess
import sys
import time


def main():
    stopping = False

    def stop(_signal, _frame):
        nonlocal stopping
        stopping = True

    for sig in (signal.SIGINT, signal.SIGTERM):
        signal.signal(sig, stop)

    env = {**os.environ, "OXIDNS_MCP_INTERNAL_TOKEN": secrets.token_hex(32)}
    dns = subprocess.Popen(["/usr/local/bin/oxidns-next", *sys.argv[1:]], env=env)
    mcp = None
    try:
        while not stopping and dns.poll() is None:
            if mcp is None or mcp.poll() is not None:
                mcp = subprocess.Popen(["/usr/local/bin/entrypoint", "mcp"], env=env)
            time.sleep(1)
        return dns.returncode or 0
    finally:
        children = [child for child in (dns, mcp) if child is not None]
        for child in children:
            if child.poll() is None:
                child.terminate()
        deadline = time.monotonic() + 8
        for child in children:
            try:
                child.wait(timeout=max(0, deadline - time.monotonic()))
            except subprocess.TimeoutExpired:
                child.kill()
                child.wait()


if __name__ == "__main__":
    sys.exit(main())
