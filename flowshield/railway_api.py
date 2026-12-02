import os
import subprocess
import sys
from argparse import Namespace
from pathlib import Path
from tempfile import TemporaryDirectory

import uvicorn

from .cli import DEFAULT_CONFIG, replay
from .ledger import Ledger
from .v3_engine import V3Engine
from .v3_runner import seed_runs
from .web import create_app

DATA_DIR = Path("/data")
APP_UID = 10001


def main():
    if os.environ.get("RAILWAY_VOLUME_MOUNT_PATH") != str(DATA_DIR):
        raise RuntimeError("Attach the Railway volume at /data before starting FlowShield.")

    # Railway mounts the volume as root. Grant access, then start the API as an unprivileged user.
    if os.getuid() == 0:
        os.chown(DATA_DIR, APP_UID, APP_UID)
        os.setgroups([])
        os.setgid(APP_UID)
        os.setuid(APP_UID)

    os.umask(0o077)
    db_path = DATA_DIR / "flowshield.sqlite3"
    if not db_path.exists() and os.environ.get("FLOWSHIELD_SEED_DEMO") == "1":
        with TemporaryDirectory(dir=DATA_DIR) as temp_dir:
            seed_path = Path(temp_dir) / db_path.name
            replay(Namespace(config=DEFAULT_CONFIG, file=None, session="demo"), Ledger(seed_path))
            seed_path.replace(db_path)
    ledger = Ledger(db_path)
    seed_runs(V3Engine(db_path))
    app = create_app(ledger, hosted=True)
    worker = None
    seconds = int(os.environ.get("FLOWSHIELD_PAPER_SECONDS", "0"))
    if seconds:
        # A stable operator-selected ID makes rolling restarts resume the same deadline.
        session = os.environ.get("FLOWSHIELD_PAPER_SESSION", "live-paper")
        command = ["paper", "--session", session]
        if os.environ.get("FLOWSHIELD_PAPER_CONTINUOUS") == "1":
            command = ["rolling", "--series", session, "--storage-mib", os.environ.get("FLOWSHIELD_PAPER_STORAGE_MIB", "256")]
        worker = subprocess.Popen(
            [
                sys.executable,
                "-m",
                "flowshield.v3_runner",
                "--db",
                str(db_path),
                *command,
                "--seconds",
                str(seconds),
                "--interval",
                os.environ.get("FLOWSHIELD_PAPER_INTERVAL", "5"),
            ]
        )
    try:
        uvicorn.run(app, host="0.0.0.0", port=int(os.environ.get("PORT", "8000")))
    finally:
        if worker and worker.poll() is None:
            worker.terminate()
            try:
                worker.wait(timeout=5)
            except subprocess.TimeoutExpired:
                worker.kill()
                worker.wait()


if __name__ == "__main__":
    main()
