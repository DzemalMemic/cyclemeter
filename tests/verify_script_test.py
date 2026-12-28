import os
from pathlib import Path
import shutil
import subprocess
import tempfile
import unittest


# Exercise the shell verification driver with substitute commands to check its failure handling
# without running the full build matrix.
class VerifyScriptTest(unittest.TestCase):
    # Make the cmake, ctest and clang-format substitutes fail. Verify that the script still runs
    # later checks and returns a nonzero status.
    def test_failed_steps_make_the_script_fail_without_stopping_later_checks(self):
        script = Path(__file__).resolve().parents[1] / "scripts" / "verify.sh"
        with tempfile.TemporaryDirectory() as directory:
            checkout = Path(directory)
            scripts = checkout / "scripts"
            tools = checkout / "bin"
            scripts.mkdir()
            tools.mkdir()
            shutil.copyfile(script, scripts / script.name)
            for name in ("cmake", "ctest", "clang-format"):
                tool = tools / name
                tool.write_text("#!/bin/sh\nexit 42\n", encoding="utf-8")
                tool.chmod(0o755)

            environment = dict(os.environ, PATH=os.pathsep.join((str(tools), os.environ["PATH"])))
            result = subprocess.run(
                ["bash", str(scripts / script.name)], env=environment, capture_output=True, text=True
            )

            self.assertIn("FAIL clang19", result.stdout)
            self.assertIn("FAIL marks-disabled", result.stdout)
            self.assertNotEqual(result.returncode, 0)


if __name__ == "__main__":
    unittest.main()
