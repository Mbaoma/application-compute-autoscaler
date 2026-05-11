from __future__ import annotations

import argparse
import json
import logging
import os
import signal
import time
from collections import deque
from dataclasses import dataclass
from datetime import datetime, timezone
from pathlib import Path
from typing import Deque, Optional

import boto3
from botocore.config import Config
from botocore.exceptions import BotoCoreError, ClientError

# Variables

STATE_FILE_PATH = Path("/tmp/savannah_state.json")
CPU_THRESHOLD = 0.90
WINDOW_SIZE = 60
SAMPLE_INTERVAL = 1
UPLOAD_RETRIES = 3
TERMINATION_TIMEOUT = 10

logging.basicConfig(
    level=os.getenv("LOG_LEVEL", "INFO").upper(),
    format="%(asctime)s %(levelname)s %(name)s %(message)s",
)
LOGGER = logging.getLogger("aether_watchdog")

@dataclass
class WatchdogConfig:
    pidfile: Path
    minio_endpoint: str
    access_key: str
    secret_key: str
    bucket: str
    hostname: str

def load_config(pidfile: str) -> WatchdogConfig:
    def require(name: str) -> str:
        value = os.getenv(name, "").strip()
        if not value:
            raise RuntimeError(f"Missing required env: {name}")
        return value

    return WatchdogConfig(
        pidfile=Path(pidfile),
        minio_endpoint=os.getenv("MINIO_ENDPOINT_URL", "http://savannah-minio:9000"),
        access_key=require("MINIO_ACCESS_KEY"),
        secret_key=require("MINIO_SECRET_KEY"),
        bucket=os.getenv("AETHER_BUCKET", "savannah-checkpoints"),
        hostname=Path("/etc/hostname").read_text().strip(),
    )

class CpuSampler:
    def __init__(self):
        self.prev_total, self.prev_idle = self._read()

    def _read(self) -> tuple[int, int]:
        line = Path("/proc/stat").read_text().splitlines()[0]
        parts = list(map(int, line.split()[1:]))
        total = sum(parts)
        idle = parts[3] + parts[4]
        return total, idle

    def sample(self) -> float:
        total, idle = self._read()

        total_delta = total - self.prev_total
        idle_delta = idle - self.prev_idle

        self.prev_total, self.prev_idle = total, idle

        if total_delta <= 0:
            return 0.0

        return max(0.0, min(1.0, 1 - (idle_delta / total_delta)))

class SimulationProcess:
    def __init__(self, pidfile: Path):
        self.pidfile = pidfile

    def get_pid(self) -> Optional[int]:
        if not self.pidfile.exists():
            return None

        raw = self.pidfile.read_text().strip()
        if not raw.isdigit():
            return None

        pid = int(raw)
        return pid if pid > 0 else None

    def is_alive(self, pid: int) -> bool:
        try:
            os.kill(pid, 0)
            return True
        except ProcessLookupError:
            return False
        except PermissionError:
            return True

    def signal(self, pid: int, sig: signal.Signals):
        if not self.is_alive(pid):
            LOGGER.warning("PID %s not running", pid)
            return

        os.kill(pid, sig)
        LOGGER.info("Sent %s to PID %s", sig.name, pid)

    def terminate(self, pid: int):
        self.signal(pid, signal.SIGTERM)

        deadline = time.time() + TERMINATION_TIMEOUT
        while time.time() < deadline:
            if not self.is_alive(pid):
                LOGGER.info("PID %s exited cleanly", pid)
                return
            time.sleep(1)

        self.signal(pid, signal.SIGKILL)
        LOGGER.warning("Forced kill PID %s", pid)

class CheckpointStore:
    def __init__(self, config: WatchdogConfig):
        self.config = config

    def _client(self):
        return boto3.client(
            "s3",
            endpoint_url=self.config.minio_endpoint,
            aws_access_key_id=self.config.access_key,
            aws_secret_access_key=self.config.secret_key,
            region_name="us-east-1",
            config=Config(s3={"addressing_style": "path"}),
        )

    def ensure_bucket(self, client):
        try:
            client.head_bucket(Bucket=self.config.bucket)
        except ClientError:
            client.create_bucket(Bucket=self.config.bucket)

    def upload(self, file: Path) -> bool:
        key = f"{self.config.hostname}/{datetime.now(timezone.utc).strftime('%Y%m%dT%H%M%SZ')}.json"

        for attempt in range(UPLOAD_RETRIES):
            try:
                client = self._client()
                self.ensure_bucket(client)
                client.upload_file(str(file), self.config.bucket, key)
                LOGGER.info("Uploaded checkpoint %s", key)
                return True
            except Exception as e:
                LOGGER.warning("Upload failed (%s): %s", attempt + 1, e)
                time.sleep(2 ** attempt)

        LOGGER.error("All uploads failed")
        return False

class AetherWatchdog:
    def __init__(self, config: WatchdogConfig):
        self.config = config
        self.cpu = CpuSampler()
        self.sim = SimulationProcess(config.pidfile)
        self.store = CheckpointStore(config)
        self.samples: Deque[float] = deque(maxlen=WINDOW_SIZE)
        self.shutdown_requested = False
        self.last_pid = None

        signal.signal(signal.SIGTERM, self._handle_shutdown)
        signal.signal(signal.SIGINT, self._handle_shutdown)

    def _handle_shutdown(self, *_):
        LOGGER.info("Shutdown requested")
        self.shutdown_requested = True

    def _should_checkpoint(self, pid: int) -> bool:
        return (
            len(self.samples) == WINDOW_SIZE
            and all(s > CPU_THRESHOLD for s in self.samples)
            and pid != self.last_pid
        )

    def _write_state(self, pid: Optional[int], reason: str):
        payload = {
            "hostname": self.config.hostname,
            "timestamp": datetime.now(timezone.utc).isoformat(),
            "simulation_pid": pid,
            "cpu_samples": list(self.samples),
            "reason": reason,
        }

        STATE_FILE_PATH.write_text(json.dumps(payload, indent=2))
        LOGGER.info("State written")

    def checkpoint(self, pid: Optional[int], reason: str):
        self._write_state(pid, reason)
        self.store.upload(STATE_FILE_PATH)

        if pid:
            self.sim.signal(pid, signal.SIGUSR1)
            self.sim.terminate(pid)

    def run(self):
        LOGGER.info("Watchdog started")

        while not self.shutdown_requested:
            time.sleep(SAMPLE_INTERVAL)

            try:
                usage = self.cpu.sample()
            except Exception as e:
                LOGGER.warning("CPU read failed: %s", e)
                continue

            self.samples.append(usage)

            pid = self.sim.get_pid()
            if pid is None or not self.sim.is_alive(pid):
                self.last_pid = None
                continue

            if self._should_checkpoint(pid):
                LOGGER.warning("Checkpoint: threshold exceeded!")
                self.checkpoint(pid, "cpu_threshold")
                self.last_pid = pid

        pid = self.sim.get_pid()
        try:
            self.checkpoint(pid, "shutdown")
        except Exception as e:
            LOGGER.exception("Final checkpoint failed: %s", e)

        LOGGER.info("Watchdog exiting")

def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--pidfile", required=True)
    args = parser.parse_args()

    config = load_config(args.pidfile)
    watchdog = AetherWatchdog(config)
    watchdog.run()


if __name__ == "__main__":
    main()