"""pythonLab export: valid Python that keeps the program's structure; no model requests."""
import json
from pathlib import Path
import sys
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "biobot"))
import exporters  # noqa: E402
import protocol_lang as lang  # noqa: E402
from test_protocol_lang import DILUTION  # noqa: E402


class ExportTest(unittest.TestCase):
    def test_pythonlab_keeps_loops_and_parameters(self):
        code, ext = exporters.export(json.dumps(DILUTION), "pythonlab")
        compile(code, "process" + ext, "exec")
        self.assertIn("for i in range(1, (n_points)-1 + 1):", code)
        self.assertIn("target=f'B{i+1}'", code)

    def test_invalid_protocol_is_refused(self):
        with self.assertRaises(lang.ProtocolError):
            exporters.export(json.dumps({**DILUTION, "program": [{"transfer": {"from": "nope:A1", "to": "plate:A1", "volume": 10}}]}), "pythonlab")


if __name__ == "__main__":
    unittest.main()
