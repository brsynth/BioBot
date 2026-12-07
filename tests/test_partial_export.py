"""Partial exports must be real artifacts with independently reviewed limitations."""
import copy
from pathlib import Path
import sys
import unittest
from unittest.mock import Mock

sys.path.insert(0,str(Path(__file__).resolve().parents[1]/'biobot'))
from partial_export import generate_partial_export, is_refusal


class PartialExportTests(unittest.TestCase):
    def candidate(self):
        return {'code':'Source;Destination;Volume\nA1;A5;70\nA12;A5;50\n','format':'csv',
            'included':['The two transfers, in order.'],'omitted':['Mixing and tip-change commands.'],
            'setup':['Configure compatible labware and tools in the device software.',
                     'Insert mixing after each transfer pair and configure fresh tips.'],
            'sources':['https://manufacturer.example/manual/import']}

    def generate(self,candidate=None,review=None):
        ask=Mock(side_effect=[self.candidate() if candidate is None else candidate,
            {'usable':True,'limitations_complete':True,'issues':[]} if review is None else review])
        result=generate_partial_export({'program':[]},'Test device','Documented import reference',ask)
        return result,ask

    def test_documented_partial_file_keeps_omissions_and_manual_steps_in_its_warning(self):
        result,ask=self.generate()
        self.assertEqual(result['format'],'csv')
        self.assertTrue(result['code'].startswith('Source;Destination;Volume'))
        self.assertIn('Mixing and tip-change commands',result['warning'])
        self.assertIn('after each transfer pair',result['warning'])
        self.assertIn('not a complete device application',result['warning'])
        self.assertIn('https://manufacturer.example/manual/import',result['warning'])
        self.assertEqual(ask.call_count,2)

    def test_refusal_prose_or_malformed_csv_is_not_a_downloadable_artifact(self):
        for code in ("I can’t produce a working file.",'Source;Destination;Volume\nA1;A5\n','Manual setup instructions only'):
            candidate=self.candidate();candidate['code']=code
            result,ask=self.generate(candidate)
            self.assertIsNone(result)
            self.assertEqual(ask.call_count,1)
        self.assertTrue(is_refusal('**I cannot generate the proprietary file.'))

    def test_missing_manual_steps_sources_or_reviewed_limitations_reject_the_artifact(self):
        for key in ('setup','sources','included'):
            candidate=self.candidate();candidate[key]=[]
            self.assertIsNone(self.generate(candidate)[0])
        for review in ({'usable':False,'limitations_complete':True,'issues':[]},
                       {'usable':True,'limitations_complete':False,'issues':[]},
                       ):
            self.assertIsNone(self.generate(review=review)[0])
        result=self.generate(review={'usable':True,'limitations_complete':True,'issues':['Software version not verified.']})[0]
        self.assertIn('Review notes:\n- Software version not verified.',result['warning'])

    def test_cited_passages_are_checked_in_the_fetched_sources_and_given_to_the_review(self):
        page='Intro. Import: columns Source;Destination;Volume separated by semicolons. End.'
        candidate=self.candidate();candidate['evidence']=[{'url':candidate['sources'][0],'quote':'columns  Source;Destination;Volume separated'}]
        ask=Mock(side_effect=[candidate,{'usable':True,'limitations_complete':True,'issues':[]}])
        result=generate_partial_export({'program':[]},'Test device','Docs',ask,fetch_text=lambda url:page)
        self.assertEqual(result['format'],'csv')
        self.assertIn('Verbatim excerpts fetched by BioBot',ask.call_args_list[1].args[0])
        candidate['evidence']=[{'url':candidate['sources'][0],'quote':'an invented import passage'}]
        ask=Mock(side_effect=[candidate])
        self.assertIsNone(generate_partial_export({'program':[]},'Test device','Docs',ask,fetch_text=lambda url:page))

    def test_a_first_try_without_a_file_is_retried_with_the_text_of_the_sources_it_cited(self):
        page='Intro. Import: columns Source;Destination;Volume separated by semicolons. End.'
        first=self.candidate();first.update(code=None,format='none',evidence=[{'url':first['sources'][0],'quote':'columns Source;Destination;Volume separated'}])
        second=self.candidate();second['evidence']=first['evidence']
        ask=Mock(side_effect=[first,second,{'usable':True,'limitations_complete':True,'issues':[]}])
        result=generate_partial_export({'program':[]},'Test device','Docs',ask,fetch_text=lambda url:page)
        self.assertEqual(result['format'],'csv')
        self.assertIn('separated by semicolons',ask.call_args_list[1].args[0])

    def test_input_protocol_is_not_allowed_as_a_partial_device_export(self):
        candidate=self.candidate();candidate.update(format='json',code='{"device":"Test device","program":[]}')
        self.assertIsNone(self.generate(candidate)[0])

    def test_partial_review_checks_external_plate_setup_without_demanding_an_application(self):
        candidate = self.candidate()
        candidate['setup'] = ['Select a documented compatible source plate and its fluid calibration in the device software.',
                              'Verify the example liquid is supported before running.']
        result, ask = self.generate(candidate)
        self.assertIn('fluid calibration', result['warning'])
        self.assertIn('Verify the example liquid', result['warning'])
        prompt = ask.call_args_list[-1].args[0]
        self.assertIn('Do not reject a documented file solely because labware definitions', prompt)
        self.assertIn('physical compatibility checks must be explicit in the warning', prompt)

    def test_rejected_partial_export_logs_the_actual_review_issues(self):
        log = Mock()
        ask = Mock(side_effect=[self.candidate(), {'usable': False, 'limitations_complete': False,
                   'issues': ['Transfer volume unit is not supported.', 'Missing calibration precondition.']}])
        self.assertIsNone(generate_partial_export({'program': []}, 'Device', 'Docs', ask, log))
        reason = log.call_args.args[1].split('\n', 1)[0]
        self.assertIn('Transfer volume unit is not supported.', reason)
        self.assertIn('Missing calibration precondition.', reason)

