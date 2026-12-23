"""Serialize the local scheduler and manual refreshes."""
import fcntl
import subprocess
import sys

from . import config as c


def main():
    c.STATE.parent.mkdir(parents=True, exist_ok=True)
    with c.STATE.with_suffix(".lock").open("a") as lock:
        try:
            fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except BlockingIOError:
            sys.exit("A paper refresh is already running.")

        def run(module, *args):
            c.require_running()
            return subprocess.run([sys.executable, "-m", module, *args]).returncode

        failures = [m for m in ("fund.run", "investors.run") if run(m)]
        if failures:
            sys.exit(f"Managed and committee paused. Failed sources: {', '.join(failures)}")
        if run("fund.discovery"):
            print("Discovery unavailable. Continuing paper accounts.", file=sys.stderr)
        if run("fund.managed") or run("fund.monitor") or run("fund.committee", "--scheduled"):
            sys.exit("Paper review incomplete. Check the run log.")


if __name__ == "__main__":
    main()
