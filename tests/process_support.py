"""Find child processes of the test process with ps, the same check used for the MCP server (task 7.1).

Only children of the current process are counted, so a server left running by another program is
not reported as a leak of this test run.
"""

import os
import subprocess
import time

MCP_SERVER_MARKER = "src.mcp_server"


def child_pids(needle: str = MCP_SERVER_MARKER) -> set[int]:
    """PIDs of children of this process whose command line contains `needle`."""
    listing = subprocess.run(
        ["ps", "-A", "-o", "pid=,ppid=,command="], capture_output=True, text=True, check=True
    ).stdout
    pids: set[int] = set()
    for line in listing.splitlines():
        parts = line.split(None, 2)
        if len(parts) == 3 and parts[1] == str(os.getpid()) and needle in parts[2]:
            pids.add(int(parts[0]))
    return pids


def wait_until_dead(pid: int, timeout_s: float = 5.0) -> bool:
    """Poll until `pid` has exited. A zombie counts as exited, because its pipes are already closed."""
    deadline = time.monotonic() + timeout_s
    while time.monotonic() < deadline:
        state = subprocess.run(["ps", "-o", "stat=", "-p", str(pid)], capture_output=True, text=True).stdout.strip()
        if not state or state.startswith("Z"):
            return True
        time.sleep(0.05)
    return False


def wait_until_gone(pids: set[int], timeout_s: float = 5.0) -> set[int]:
    """Poll until none of `pids` is still a child of this process. Returns the PIDs still present."""
    deadline = time.monotonic() + timeout_s
    remaining = set(pids) & child_pids()
    while remaining and time.monotonic() < deadline:
        time.sleep(0.05)
        remaining = set(pids) & child_pids()
    return remaining
