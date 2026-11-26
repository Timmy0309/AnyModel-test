"""Sample Linux cgroup v2 CPU/memory; stop when SSH stdin closes."""
from datetime import datetime, timezone
import json
from pathlib import Path
import subprocess
import sys
import threading
import time


def main():
    pid = subprocess.check_output(["docker", "inspect", "--format", "{{.State.Pid}}", sys.argv[1]], text=True).strip()
    relative = next(line.split(":", 2)[2] for line in Path(f"/proc/{pid}/cgroup").read_text().splitlines() if line.startswith("0::"))
    group = Path("/sys/fs/cgroup") / relative.lstrip("/")
    stopped = threading.Event()

    def collect():
        previous = None
        while not stopped.is_set():
            cpu = dict(line.split() for line in (group / "cpu.stat").read_text().splitlines())
            usage = int(cpu["usage_usec"])
            now = time.monotonic()
            row = {"timestamp_utc": datetime.now(timezone.utc).isoformat(),
                   "memory_bytes": int((group / "memory.current").read_text()),
                   "cpu_percent_one_core": None if previous is None else (usage - previous[1]) / (now - previous[0]) / 10000}
            print(json.dumps(row), flush=True)
            previous = (now, usage)
            stopped.wait(1)

    worker = threading.Thread(target=collect, daemon=True)
    worker.start()
    if len(sys.argv) > 2:
        time.sleep(int(sys.argv[2]))
    else:
        sys.stdin.buffer.read()
    stopped.set()
    worker.join(timeout=3)


if __name__ == "__main__":
    main()
