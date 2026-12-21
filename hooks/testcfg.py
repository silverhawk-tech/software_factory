"""Test helper: point DEV_SKILLS_CONFIG at a temp config whose projects_file is the fixture policy, so tests do not depend on the owner's reference/projects.json."""
import atexit, json, os, shutil, tempfile

FIXTURE = os.path.join(os.path.dirname(os.path.abspath(__file__)), "testdata", "projects-fixture.json")

def use_fixture_policy(extra=None):
    d = tempfile.mkdtemp(prefix="dscfg-"); atexit.register(shutil.rmtree, d, True)  # no dscfg-* left in /tmp after a test run
    cfg = os.path.join(d, "config.json")
    with open(cfg, "w") as f: json.dump(dict(projects_file=FIXTURE, **(extra or {})), f)
    os.environ["DEV_SKILLS_CONFIG"] = cfg
    os.environ["DEV_SKILLS_TEST_MODE"] = "1"
    return cfg
