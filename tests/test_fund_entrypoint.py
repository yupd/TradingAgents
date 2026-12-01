import subprocess
import sys
from pathlib import Path

import pytest


@pytest.mark.smoke
def test_installed_entrypoint_knows_fund():
    script = Path(sys.executable).with_name("tradingagents")

    result = subprocess.run(
        [str(script), "fund", "5698"],
        capture_output=True,
        text=True,
        timeout=60,
    )

    assert result.returncode == 2
    assert "ModuleNotFoundError" not in result.stderr
