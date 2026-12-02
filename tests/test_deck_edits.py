"""Direct workspace edits never generate or simulate protocols."""
import copy
import json
from pathlib import Path
import sys
import types
import unittest
from unittest.mock import Mock
sys.path.insert(0,str(Path(__file__).resolve().parents[1]/'biobot'))
from deck_edits import apply_deck_edits, plan_deck_edit


class DeckEditTests(unittest.TestCase):
    def setUp(self):
        self.snapshot = {'code':None,'originalCode':None,'changes':[], 'layout':{
            'platform':'Robot XYZ','layout_type':'grid','positions':[
                {'id':'1','type':'reservoir','labware':'res','x':0,'y':0,'configurable':True,'visual':{'color':'blue'}},
                {'id':'2','type':'empty','x':20,'y':0,'configurable':True},
                {'id':'3','type':'module','fixed':True}],
            'steps':[], 'initial_wells':[], 'instruments':[]}}
        self.resolve = Mock(return_value={'id':'plate_96','name':'Plate 96','type':'plate','well_count':96,'well_rows':8,'well_columns':12})

    def test_move_preserves_geometry_and_unrelated_items_without_touching_input(self):
        original=copy.deepcopy(self.snapshot)
        result=apply_deck_edits(self.snapshot,[{'type':'move_labware','from_slot':'1','to_slot':'2'}],self.resolve)
        self.assertEqual(self.snapshot,original)
        self.assertEqual(result['layout']['positions'][1]['labware'],'res')
        self.assertEqual(result['layout']['positions'][1]['x'],20)
        self.assertEqual(result['layout']['positions'][1]['visual'],{'color':'blue'})
        self.assertEqual(result['layout']['positions'][2],original['layout']['positions'][2])
        self.assertIsNone(result['code'])
        self.assertEqual(result['changes'],[])
        self.resolve.assert_not_called()

    def test_replace_uses_catalog_geometry_and_existing_protocol_is_not_rewritten(self):
        self.snapshot['code']='original protocol'
        self.snapshot['originalLayout']=copy.deepcopy(self.snapshot['layout'])
        result=apply_deck_edits(self.snapshot,[{'type':'set_labware','slot':'1','item':'Plate 96'}],self.resolve)
        pos=result['layout']['positions'][0]
        self.assertEqual((pos['labware'],pos['well_rows'],pos['well_columns']),('plate_96',8,12))
        self.assertNotIn('visual',pos)
        self.assertEqual(result['code'],'original protocol')
        self.assertEqual(result['changes'][0]['type'],'change_labware')
        self.assertEqual(result['originalLayout'],self.snapshot['originalLayout'])

    def test_invalid_operation_cannot_partially_apply_or_modify_fixed_hardware(self):
        original=copy.deepcopy(self.snapshot)
        for ops in ([{'type':'remove_labware','slot':'3'}],
                    [{'type':'move_labware','from_slot':'1','to_slot':'9'}],
                    [{'type':'set_labware','slot':'2','item':'Plate 96'},{'type':'remove_labware','slot':'3'}]):
            with self.assertRaises(ValueError):
                apply_deck_edits(self.snapshot,ops,self.resolve)
            self.assertEqual(self.snapshot,original)

    def test_rename_is_only_visual_and_needs_no_protocol_reconciliation(self):
        self.snapshot['code']='existing protocol'
        result=apply_deck_edits(self.snapshot,[{'type':'rename_labware','slot':'1','name':'Buffer'}],self.resolve)
        self.assertEqual(result['layout']['positions'][0]['labware_display'],'Buffer')
        self.assertEqual(result['changes'],[])
        self.assertEqual(result['code'],'existing protocol')

    def test_move_preserves_well_contents_and_playback_references(self):
        self.snapshot['code']='existing protocol'
        layout=self.snapshot['layout']
        layout['initial_wells']=[{'slot':'1','well':'A1','volume_ul':10}]
        layout['steps']=[{'source':{'slot':'1','wells':['A1']},'volume_changes':[{'slot':'1','delta_ul':-1}]}]
        result=apply_deck_edits(self.snapshot,[{'type':'move_labware','from_slot':'1','to_slot':'2'}],self.resolve)
        self.assertEqual(result['layout']['initial_wells'][0]['slot'],'2')
        self.assertEqual(result['layout']['steps'][0]['source']['slot'],'2')
        self.assertEqual(result['layout']['steps'][0]['volume_changes'][0]['slot'],'2')

    def test_replacement_updates_the_paired_plate_projection(self):
        self.snapshot['layout']['positions'][0].update(type='plate',role='source')
        self.snapshot['layout']['plates']={'source':{'type':'old_plate','format':384}}
        result=apply_deck_edits(self.snapshot,[{'type':'set_labware','slot':'1','item':'Plate 96'}],self.resolve)
        self.assertEqual(result['layout']['plates']['source']['type'],'plate_96')
        self.assertEqual(result['layout']['plates']['source']['format'],96)

    def test_fixed_instruments_cannot_be_changed(self):
        self.snapshot['layout']['instruments']=[{'model':'head','mount':'head','configurable':False}]
        with self.assertRaisesRegex(ValueError,'fixed'):
            apply_deck_edits(self.snapshot,[{'type':'remove_instrument','mount':'head'}],self.resolve)
        self.assertEqual(self.snapshot['layout']['instruments'][0]['model'],'head')

    def test_ambiguous_request_is_a_short_clarification_not_protocol_generation(self):
        client=Mock()
        client.responses.create.return_value.output_text=json.dumps({'message':'Which plate do you mean?','operations':[]})
        plan=plan_deck_edit('Move that plate',[],client,'model')
        self.assertEqual(plan['operations'],[])
        self.assertEqual(client.responses.create.call_count,1)


if __name__=='__main__':
    unittest.main()
