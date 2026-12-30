"""The app as a server that a test can kill in the middle of its work (crash_hook.py, test_killed_midway.py).

    with run_server(vault, app="crash_app:app", env={"RB_CRASH_ARM": str(arm)}) as srv:
        arm.write_text(json.dumps({"at": "rename .*Notes/", "half": True}))"""
import crash_hook  # noqa: F401  (before anything of the app)
from research_brain.server import app  # noqa: F401
