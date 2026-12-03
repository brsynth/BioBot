"""Exports to pythonLab, LabOP, Autoprotocol, PyLabRobot and Markdown: well-formed output faithful to the protocol; no model requests."""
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

    def test_every_format_is_well_formed(self):
        protocol = json.dumps({**DILUTION, "program": DILUTION["program"] + [
            {"mix": {"at": "plate:B1..B2", "volume": 50, "repeats": 2}}, {"wait": {"minutes": 1}},
            {"device_op": {"name": "shake", "at": "plate", "with": "p300", "parameters": {"rpm": 500}}}]})
        for fmt in exporters.FORMATS:
            code, ext = exporters.export(protocol, fmt)
            json.loads(code) if ext == ".json" else compile(code, fmt, "exec") if ext == ".py" else None

    def test_unrolled_formats_follow_the_simulator(self):
        transfers = [t for i in json.loads(exporters.export(json.dumps(DILUTION), "autoprotocol")[0])["instructions"]
                     for g in i["groups"] for t in g["transfer"]]
        self.assertEqual(len(transfers), len(lang.movements(DILUTION)))
        self.assertEqual(transfers[-1], {"from": "plate/16", "to": "plate/17", "volume": "100:microliter",
                                         "mix_after": {"volume": "100:microliter", "repetitions": 3}})
        code = exporters.export(json.dumps(DILUTION), "pylabrobot")[0]
        self.assertEqual(code.count("pick_up_tips"), len(lang.movements(DILUTION)))

    def test_markdown_keeps_loops(self):
        self.assertIn("For `i` from `1` to `{n_points}-1`:", exporters.export(json.dumps(DILUTION), "markdown")[0])

    def test_invalid_protocol_is_refused(self):
        with self.assertRaises(lang.ProtocolError):
            exporters.export(json.dumps({**DILUTION, "program": [{"transfer": {"from": "nope:A1", "to": "plate:A1", "volume": 10}}]}), "pythonlab")


if __name__ == "__main__":
    unittest.main()
