import os
import tempfile

from policylens.adapters.registry import CAPABILITIES, PROVIDER_KEYS

# Tests run the app in Inngest dev mode; production mode needs signing keys (see Settings.validate).
os.environ.setdefault("INNGEST_DEV", "1")
# APP_ENV has no default (Settings.validate); the suite is the test environment, so simulators are allowed.
os.environ["APP_ENV"] = "test"

# The suite always runs on simulators: no provider key from the environment or a .env file reaches it.
for _name in PROVIDER_KEYS:
    os.environ[_name] = ""
for _cap in CAPABILITIES:
    os.environ.pop(f"{_cap.upper()}_PROVIDER", None)
os.environ.setdefault("SIM_DIR", tempfile.mkdtemp(prefix="policylens-sim-"))
