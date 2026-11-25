import os
from argparse import Namespace
from pathlib import Path
from tempfile import TemporaryDirectory

import uvicorn

from .cli import DEFAULT_CONFIG, replay
from .ledger import Ledger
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
    uvicorn.run(create_app(ledger, hosted=True), host="0.0.0.0", port=int(os.environ.get("PORT", "8000")))


if __name__ == "__main__":
    main()
