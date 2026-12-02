"""Stopping prevents later generation phases and terminates the owned process group."""
from concurrent.futures import CancelledError
from pathlib import Path
import subprocess
import sys
from threading import Event
import unittest
from unittest.mock import patch

sys.path.insert(0,str(Path(__file__).resolve().parents[1]/'biobot'))
try:
    import engine
except ImportError as error:
    raise unittest.SkipTest(f'requires app dependencies: {error}')


class ChatCancellationTests(unittest.TestCase):
    def test_stop_during_classification_does_not_start_questionnaire_or_generation(self):
        stop=Event()
        def classify(*args,**kwargs):
            stop.set()
            return 'code'
        with patch.object(engine,'classify_prompt',side_effect=classify), \
             patch.object(engine,'check_sufficient_info') as assess,patch.object(engine.subprocess,'Popen') as generate:
            with self.assertRaises(CancelledError):
                engine.process_user_query('Generate a protocol',[],'model',api_key='test',stop_event=stop)
        assess.assert_not_called();generate.assert_not_called()

    def test_stop_during_questionnaire_does_not_launch_a_late_subprocess(self):
        stop=Event()
        def assess(*args,**kwargs):
            stop.set()
        with patch.object(engine,'classify_prompt',return_value='code'), \
             patch.object(engine,'check_sufficient_info',side_effect=assess),patch.object(engine.subprocess,'Popen') as generate:
            with self.assertRaises(CancelledError):
                engine.process_user_query('Generate a protocol',[],'model',api_key='test',stop_event=stop)
        generate.assert_not_called()

    def test_cancel_terminates_only_the_owned_generation_and_cleans_registry(self):
        key='test-cancellation-run'
        with engine._generation_process([sys.executable,'-c','import time; time.sleep(20)'],
                stdout=subprocess.PIPE,stderr=subprocess.DEVNULL,run_key=key) as process:
            self.assertIs(engine.RUNNING[key],process)
            engine.cancel_run('another-run')
            self.assertIsNone(process.poll())
            engine.cancel_run(key)
            self.assertLess(process.wait(timeout=2),0)
        self.assertNotIn(key,engine.RUNNING)

    def test_already_stopped_generation_never_starts_a_process(self):
        stop=Event();stop.set()
        with patch.object(engine.subprocess,'Popen') as generate:
            with self.assertRaises(CancelledError):
                with engine._generation_process(['unused'],run_key='stopped',stop_event=stop):
                    self.fail('Stopped process must never start')
        generate.assert_not_called()
