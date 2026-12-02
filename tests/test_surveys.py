from pathlib import Path
import sys
import unittest

sys.path.insert(0,str(Path(__file__).resolve().parents[1]/'biobot'))
from surveys import page_answers, incomplete


class SurveyValidationTests(unittest.TestCase):
    def test_conditional_questions_use_previous_pages_and_ignore_hidden_values(self):
        page={'questions':[{'id':'details','type':'text','text':'Details','unless':{'outcome':'Failed'}}]}
        values,errors=page_answers(page,{'details':'Old successful result'},{'outcome':'Failed'}, {})
        self.assertEqual(values,{'details':''})
        self.assertEqual(errors,[])
        self.assertFalse(incomplete(page,{'outcome':'Failed',**values}))

    def test_forged_choices_scales_and_run_identifiers_do_not_pass_validation(self):
        page={'questions':[
            {'id':'choice','type':'choice','text':'Choice','options':['Yes','No']},
            {'id':'scale','type':'scale','text':'Scale','min':1,'max':5},
            {'id':'run','type':'protocol_run','text':'Run'}]}
        values,errors=page_answers(page,{'choice':'Other','scale':'6','run':'peer-run'},{},{'own-run':'Own run'})
        self.assertEqual(len(errors),3)
        self.assertTrue(incomplete(page,values))
        values,errors=page_answers(page,{'choice':'Yes','scale':'5','run':'own-run'},{},{'own-run':'Own run'})
        self.assertEqual(errors,[])
        self.assertFalse(incomplete(page,values))
