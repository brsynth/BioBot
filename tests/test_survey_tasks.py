"""Survey scope and exercises match the selected device's execution interface."""
import importlib.util
from pathlib import Path
import re
import sys
import types
import unittest
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]


class SurveyTaskTests(unittest.TestCase):
    def setUp(self):
        spec = importlib.util.spec_from_file_location('tested_survey_tasks', ROOT / 'biobot/survey_tasks.py')
        self.tasks = importlib.util.module_from_spec(spec)
        modules = patch.dict(sys.modules, {
            'psycopg2': types.ModuleType('psycopg2'),
            'psycopg2.extras': types.SimpleNamespace(RealDictCursor=object),
            'device_catalog': types.SimpleNamespace(lookup_key=lambda name: re.sub(r'[\W_]+', '', name.casefold())),
        })
        modules.start()
        self.addCleanup(modules.stop)
        spec.loader.exec_module(self.tasks)

    def test_unlisted_models_cannot_generate_survey_exercises(self):
        for name in ('Hamilton Microlab STARlet', 'Tecan Fluent 480', 'Echo 550', 'Opentrons OT-20'):
            with self.subTest(name=name), self.assertRaises(self.tasks.TaskUnavailable):
                self.tasks.exercise(name)

    def test_each_echo_exercise_uses_acoustic_picklists_and_compatible_volumes(self):
        for device, kind in self.tasks.SURVEY_DEVICES.items():
            if kind != 'acoustic':
                continue
            with self.subTest(device=device):
                key, text = self.tasks.exercise(device)
                self.assertIn(device, text)
                self.assertIn('Cherry Pick CSV picklist', text)
                self.assertIn('matching aqueous fluid calibration', text)
                self.assertIn('required dead volume', text)
                self.assertNotIn('12-channel reservoir', text)
                self.assertNotIn('mix three times', text)
                volumes = [int(value) for value in re.findall(r'(\d+) nL', text)]
                self.assertEqual(len(volumes), 2)
                self.assertTrue(all(100 <= value <= 500 and value % 25 == 0 for value in volumes))
                self.assertIn('No external software or physical run is required.', text)

    def test_opentrons_uses_pipetting_and_fluent_uses_a_transfer_worklist(self):
        for device in ('Opentrons OT-2', 'Opentrons Flex', 'Tecan Fluent 780'):
            with self.subTest(device=device):
                _, text = self.tasks.exercise(device)
                self.assertIn('12-channel reservoir', text)
                self.assertIn('Use fresh tips', text)
                if device.startswith('Opentrons'):
                    self.assertIn('mix each destination three times', text)
                else:
                    self.assertIn('FluentControl GWL worklist', text)
                    self.assertIn('do not add mixing steps', text)

    def test_legacy_pipetting_exercise_cannot_be_assigned_to_echo(self):
        echo = next(name for name, kind in self.tasks.SURVEY_DEVICES.items() if kind == 'acoustic')
        with patch.object(self.tasks, 'liquid_handlers', return_value=[echo]):
            self.assertEqual(self.tasks.choose_device(None), echo)
            with self.assertRaises(self.tasks.TaskUnavailable):
                self.tasks.choose_device(None, kinds=('pipetting',))


    def test_survey_tasks_direct_participants_to_generate_code_inside_biobot(self):
        for device in self.tasks.SURVEY_DEVICES:
            _, text = self.tasks.exercise(device)
            self.assertIn('click "Generate code"', text)
            self.assertNotIn('Check it in Cherry Pick', text)
            self.assertNotIn('Use simulation if available', text)
            self.assertEqual(self.tasks.task_instructions(text), text)

    def test_existing_unfinished_task_instructions_keep_the_same_experiment(self):
        original = 'Transfer 300 nL from A5 to E4. Check it in Cherry Pick if available; a physical run is not required.'
        updated = self.tasks.task_instructions(original)
        self.assertTrue(updated.startswith('Transfer 300 nL from A5 to E4.'))
        self.assertIn('click "Generate code"', updated)
        self.assertNotIn('Check it in Cherry Pick', updated)
