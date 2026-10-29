"""Local development server with the mock site enabled."""
from __future__ import annotations

import sys
from pathlib import Path

import uvicorn

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from app import create_app
from office.config import load_config

PORT = int(sys.argv[1]) if len(sys.argv) > 1 else 8799

config = load_config()
config.update(
    {
        "use_mock_site": True,
        "mock_auto_login": True,
        "headless": True,
        "mapping_confirmed": True,
        "open_browser": False,
        "browser_profile_dir": "tmp/dev_profile",
    }
)
base = f"http://127.0.0.1:{PORT}"
app = create_app(config=config, runtime_base_url=base)
if __name__ == "__main__":
    uvicorn.run(app, host="127.0.0.1", port=PORT, log_level="info", access_log=False)
