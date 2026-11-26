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
        previous_host = None
        while not stopped.is_set():
            cpu = dict(line.split() for line in (group / "cpu.stat").read_text().splitlines())
            usage = int(cpu["usage_usec"])
            now = time.monotonic()
            row = {"timestamp_utc": datetime.now(timezone.utc).isoformat(),
                   "memory_bytes": int((group / "memory.current").read_text()),
                   "cpu_percent_one_core": None if previous is None else (usage - previous[1]) / (now - previous[0]) / 10000}
            host = [int(value) for value in Path('/proc/stat').read_text().splitlines()[0].split()[1:9]]
            if previous_host is not None:
                delta = [value - old for value, old in zip(host, previous_host)]
                total = sum(delta)
                row['host_cpu_busy_percent'] = 100 * (total - delta[3] - delta[4]) / total if total else 0
                row['host_cpu_steal_percent'] = 100 * delta[7] / total if total else 0
            memory = {line.split(':')[0]: int(line.split()[1]) * 1024 for line in Path('/proc/meminfo').read_text().splitlines() if line.startswith(('MemTotal:', 'MemAvailable:'))}
            row['host_memory_used_bytes'] = memory['MemTotal'] - memory['MemAvailable']
            previous_host = host
            previous = (now, usage)
            established = 0
            for protocol in ('tcp', 'tcp6'):
                for line in Path(f'/proc/{pid}/net/{protocol}').read_text().splitlines()[1:]:
                    fields = line.split()
                    if fields[1].endswith(':01BB') and fields[3] == '01':
                        established += 1
            row['established_tcp_443'] = established
            print(json.dumps(row), flush=True)
            stopped.wait(float(sys.argv[3]) if len(sys.argv) > 3 else 1)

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
