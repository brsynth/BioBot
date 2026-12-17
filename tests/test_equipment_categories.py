import sys
from pathlib import Path
import unittest
sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'biobot'))
from equipment_categories import categories_for, clean_categories


class EquipmentCategoryTests(unittest.TestCase):
    def test_legacy_capabilities_allow_several_families_without_matching_brand_names(self):
        self.assertEqual(categories_for({'features':['Liquid-handling', 'fluorescence detection']}),
                         ['Liquid handling', 'Analysis & detection'])
        self.assertEqual(categories_for({'name':'Pipette Robot','features':[]}), [])

    def test_custom_categories_and_explicit_admin_corrections_are_preserved(self):
        self.assertEqual(categories_for({'categories':[' Custom   family ', 'custom family', 'liquid HANDLING'],
                                         'features':['imaging']}), ['Custom family', 'Liquid handling'])
        self.assertEqual(categories_for({'categories':[], 'features':['imaging']}), [])

    def test_invalid_categories_are_rejected(self):
        for invalid in ('Liquid handling', [None], [''], ['a'*81], ['x']*21):
            with self.assertRaises(ValueError):
                clean_categories(invalid)

    def test_acoustic_droplet_ejection_and_fluid_transfers_are_liquid_handling(self):
        for capability in ('Acoustic droplet ejection', 'Acoustic transfer',
                           'Transfer variable fluid heights in one fluid-transfer run',
                           'Liquid transfer protocols'):
            self.assertIn('Liquid handling', categories_for({'features':[capability]}))
        self.assertNotIn('Liquid handling', categories_for({'features':['Sample transport and plate transfer']}))

    def test_documented_interface_can_classify_legacy_profiles_without_features(self):
        self.assertIn('Liquid handling', categories_for({'programming_interface':'Execute liquid-transfer protocols from CSV pick lists.'}))
        self.assertEqual(categories_for({'categories':[], 'programming_interface':'Execute liquid-transfer protocols.'}), [])

    def test_discovery_requires_real_categories_and_fills_documented_capability_omissions(self):
        from equipment_categories import require_discovered_categories
        for value in ({'features':[]}, {'categories':['Uncategorized']}, {'categories':['Other']}):
            with self.assertRaisesRegex(ValueError,'equipment category'):
                require_discovered_categories(value)
        profile=require_discovered_categories({'categories':[], 'features':['Acoustic droplet ejection']})
        self.assertEqual(profile['categories'],['Liquid handling'])
        profile=require_discovered_categories({'categories':['Custom instrument family'], 'features':['Pipetting']})
        self.assertEqual(profile['categories'],['Custom instrument family','Liquid handling'])

    def test_operating_sensor_detection_is_not_an_analytical_capability(self):
        profile = {'features': ['Pipetting', 'Liquid level detection', 'Tip presence detection', 'Collision detection']}
        self.assertEqual(categories_for(profile), ['Liquid handling'])
        self.assertIn('Analysis & detection', categories_for({'features': ['Analyte detection']}))
        self.assertIn('Analysis & detection', categories_for({'features': ['Fluorescence detection']}))


class RobotScopeTests(unittest.TestCase):
    def test_requires_explicit_source_backed_robot_verification(self):
        from equipment_categories import is_liquid_handling_robot
        evidence = [{'url': 'https://maker.example/manual', 'claim': 'Programmable source/destination well transfers and volumes'}]
        robot = {'programmable': True, 'is_liquid_handling_robot': True, 'robot_evidence': evidence}
        self.assertTrue(is_liquid_handling_robot(robot))
        for change in ({'programmable': False}, {'is_liquid_handling_robot': 'true'},
                       {'robot_evidence': []}, {'robot_evidence': [{'url':'file:///manual','claim':'transfer'}]},
                       {'robot_evidence': [{'url':'https://maker.example/manual','claim':''}]},
                       {'robot_evidence': [{'url':'https://[invalid','claim':'transfer'}]}):
            with self.subTest(change=change):
                self.assertFalse(is_liquid_handling_robot({**robot, **change}))

    def test_liquid_handling_category_cannot_establish_robot_eligibility(self):
        from equipment_categories import is_liquid_handling_robot
        for name, features in [('MEDIAJET', ['Media dispensing', 'Petri dish filling']),
                               ('ImmunoWash 1575', ['Microplate washing', 'Dispensing']),
                               ('Bulk dispenser', ['Reagent dispensing']),
                               ('Unknown legacy robot', ['Pipetting'])]:
            profile = {'name': name, 'programmable': True, 'categories': ['Liquid handling'], 'features': features}
            with self.subTest(name=name):
                self.assertFalse(is_liquid_handling_robot(profile))
                self.assertFalse(is_liquid_handling_robot({**profile, 'is_liquid_handling_robot':False}))

    def test_non_liquid_devices_require_official_code_lifecycle_evidence(self):
        from equipment_categories import is_programmable_biology_device
        evidence = [{'url':'https://maker.example/manual', 'claim':'Official exact-model documentation'}]
        profile = {'programmable':True, 'is_liquid_handling_robot':False,
                   'identity':{'manufacturer':'Maker','model':'Model7'},
                   'output_type':'Method file', 'programming_interface':'Documented method API',
                   'sources':evidence, 'programmability_evidence':[{'url':'https://maker.example/manual', 'claim':'This exact model supports programmable methods'}],
                   'code_generation_evidence':[{'url':'https://maker.example/manual', 'claim':'Official method file format and programming API'}],
                   'code_verification_evidence':[{'url':'https://maker.example/validator', 'claim':'Official simulator validates the generated methods'}]}
        self.assertTrue(is_programmable_biology_device(profile))
        for field in ('programmability_evidence','code_generation_evidence','code_verification_evidence'):
            with self.subTest(field=field):
                self.assertFalse(is_programmable_biology_device({**profile,field:[]}))
        self.assertFalse(is_programmable_biology_device({**profile,'programming_interface':''}))
        self.assertFalse(is_programmable_biology_device({**profile,'identity':{'manufacturer':'Maker'}}))
        self.assertFalse(is_programmable_biology_device({**profile,'code_verification_evidence':evidence}))
