"""Separate GET-only local System process, no account or host authority."""

import argparse
import os
import sys
from pathlib import Path

import uvicorn

_SRC_DIR = Path(__file__).resolve().parent.parent / "src"
if str(_SRC_DIR) not in sys.path:
    sys.path.insert(0, str(_SRC_DIR))

from indodax_lab.web.system_api import create_system_app  # noqa: E402
from indodax_lab.web.system_readers import build_system_readers  # noqa: E402

if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--port", type=int, default=int(os.environ.get("SYSTEM_API_PORT", "8102")))
    parser.add_argument("--host", default="127.0.0.1")  # 0.0.0.0 only on a private network
    args = parser.parse_args()
    readers, _log_handler = build_system_readers()
    uvicorn.run(create_system_app(readers), host=args.host, port=args.port, proxy_headers=False)
