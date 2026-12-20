import os

# Tests run the app in Inngest dev mode; production mode needs signing keys (see Settings.validate).
os.environ.setdefault("INNGEST_DEV", "1")
