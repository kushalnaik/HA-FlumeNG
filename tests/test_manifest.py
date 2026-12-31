"""Test the manifest stays in step with the tested library version."""

from importlib.metadata import version
import json
from pathlib import Path

MANIFEST = Path(__file__).parent.parent / "custom_components/flume/manifest.json"


def test_manifest_pins_the_tested_pyflumeng_version() -> None:
    """Test users get the PyFlumeNG version the tests ran against."""
    requirements = json.loads(MANIFEST.read_text())["requirements"]
    assert requirements == [f"PyFlumeNG=={version('PyFlumeNG')}"]
