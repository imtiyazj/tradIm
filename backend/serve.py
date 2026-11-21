"""
Entry point for the backend bundled inside the Mac app (desktop/build-backend.sh).

The app starts one of these per profile (paper / live) with keys, database
path and the per-launch API token in the environment, and stops it on quit.
"""

import mimetypes
import os
import threading
import time

# Use Python's built-in type table only: the defaults also read system files
# such as /etc/apache2/mime.types, which the app sandbox doesn't allow.
mimetypes.knownfiles = []
mimetypes.init()

import uvicorn

from main import app


def _exit_with_parent():
    """If the app is killed without stopping us, don't linger holding the port."""
    parent = os.getppid()
    while True:
        time.sleep(2)
        if os.getppid() != parent:
            os._exit(0)


if __name__ == "__main__":
    threading.Thread(target=_exit_with_parent, daemon=True).start()
    uvicorn.run(
        app,
        host="127.0.0.1",
        port=int(os.environ.get("TRADIM_PORT", "8000")),
        log_level="info",
        # Only the app's web view talks to us; no proxy headers to trust.
        proxy_headers=False,
    )
