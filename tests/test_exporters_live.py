"""Exported scripts run in the real libraries: the LabOP document validates, PyLabRobot plays the protocol.

Skipped when a library is missing, unless BIOBOT_REQUIRE_EXPORT_LIBS=1 (set in CI).
"""
import asyncio
import json
import os
from pathlib import Path
import sys
import tempfile
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "biobot"))
import exporters  # noqa: E402
from test_protocol_lang import DILUTION  # noqa: E402

MIXED = {**DILUTION, "program": DILUTION["program"] + [
    {"mix": {"at": "plate:B1..B2", "volume": 50, "repeats": 2, "new_tip": "once"}},
    {"incubate": {"at": "plate", "temperature_c": 37, "minutes": 30}}, {"wait": {"minutes": 1}}]}


def library(name):
    try:
        return __import__(name)
    except ImportError:
        if os.environ.get("BIOBOT_REQUIRE_EXPORT_LIBS") == "1":
            raise
        raise unittest.SkipTest(f"{name} is not installed")


def run_script(code):
    """Execute an exported script in a scratch folder; return its globals."""
    scope, here = {"__name__": "exported"}, os.getcwd()
    with tempfile.TemporaryDirectory() as folder:
        os.chdir(folder)
        try:
            exec(compile(code, "exported.py", "exec"), scope)
        finally:
            os.chdir(here)
    return scope


class LabOPTest(unittest.TestCase):
    def test_document_validates(self):
        library("labop")
        for protocol in (DILUTION, MIXED):
            report = run_script(exporters.export(json.dumps(protocol), "labop")[0])["doc"].validate()
            self.assertEqual(len(report), 0, "\n".join(map(str, report)))


class PyLabRobotTest(unittest.TestCase):
    def test_protocol_plays_on_the_simulated_backend(self):
        library("pylabrobot")
        from pylabrobot.liquid_handling import LiquidHandler
        from pylabrobot.resources import Cor_96_wellplate_360ul_Fb
        from pylabrobot.resources.opentrons import OTDeck, opentrons_96_tiprack_300ul
        try:
            from pylabrobot.liquid_handling.backends import LiquidHandlerChatterboxBackend as Chatterbox
        except ImportError:
            from pylabrobot.liquid_handling.backends import ChatterboxBackend as Chatterbox

        async def play(protocol):
            deck = OTDeck()
            lh = LiquidHandler(backend=Chatterbox(num_channels=1), deck=deck)
            await lh.setup()
            labware = {"plate": Cor_96_wellplate_360ul_Fb(name="plate"), "res": Cor_96_wellplate_360ul_Fb(name="res"),
                       "tips": opentrons_96_tiprack_300ul(name="tips")}
            for slot, item in zip((1, 2, 3), labware.values()):
                deck.assign_child_at_slot(item, slot)
            await run_script(exporters.export(json.dumps(protocol), "pylabrobot")[0])["run"](lh, labware)
            await lh.stop()

        for protocol in (DILUTION, {**MIXED, "program": MIXED["program"][:-2]}):  # incubate has no generic PyLabRobot call
            asyncio.run(play(protocol))


if __name__ == "__main__":
    unittest.main()
