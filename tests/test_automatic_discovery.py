from pathlib import Path
import sys
import unittest
sys.path.insert(0,str(Path(__file__).resolve().parents[1]/'biobot'))
from automatic_discovery import automatic_shortlisted, incomplete_outside_shortlist


class AutomaticDiscoveryScopeTests(unittest.TestCase):
    def test_agreed_platforms_and_documented_hardware_variants_are_candidates(self):
        names=['Hamilton Microlab STARlet','Hamilton Microlab STARplus','Hamilton Microlab NIMBUS96',
               'Hamilton Microlab VANTAGE 2.0','Tecan Fluent 480','Tecan Fluent 780','Tecan Fluent 1080',
               'Tecan Freedom EVO 100','Tecan Freedom EVO 150','Tecan Freedom EVO 200',
               'Beckman Coulter Life Sciences Biomek i5','Beckman Coulter Biomek i7 Hybrid',
               'Opentrons OT-2','Opentrons Flex','Agilent Bravo Automated Liquid Handling Platform (G5563AA)',
               'Eppendorf epMotion 5070','Eppendorf epMotion 5075vt','INTEGRA Biosciences AG ASSIST PLUS',
               'Waters Andrew+','Andrew Alliance Andrew+', 'Labcyte Echo 525',
               'Beckman Coulter Life Sciences Echo 650T Plus Acoustic Liquid Handler',
               'Beckman Coulter Echo 655 Plus','Beckman Coulter Echo 655T Plus']
        for name in names:
            with self.subTest(name=name):self.assertTrue(automatic_shortlisted(name))

    def test_shortlist_does_not_expand_to_other_products_or_prefix_matches(self):
        names=['Hamilton Microlab Prep','Hamilton STAR V','Tecan HydroFlex','Tecan Veya',
               'Tecan Fluent 7800','Beckman Coulter Biomek i3','Opentrons Flex Prep',
               'Agilent AssayMAP Bravo G5571AA','Eppendorf epMotion 5073t',
               'INTEGRA Biosciences MEDIAJET','INTEGRA Biosciences ASSIST',
               'Andrew Alliance Andrew 1000R-XL','Waters Andrew',
               'Beckman Coulter Echo 655','Other vendor STARlet']
        for name in names:
            with self.subTest(name=name):self.assertFalse(automatic_shortlisted(name))

    def test_verified_identity_has_priority_over_a_misleading_display_name(self):
        profile={'name':'Tecan Fluent 780','identity':{'manufacturer':'Tecan','model':'HydroFlex'}}
        self.assertFalse(automatic_shortlisted(profile))
        self.assertTrue(automatic_shortlisted({'identity':{'manufacturer':'Hamilton Company','model':'Microlab STARlet','variant':'8-channel'}}))

    def test_cleanup_protects_ready_entries_user_requests_and_review_context(self):
        outside={'requested_name':'Agilent AssayMAP Bravo G5571AA','status':'documentation_unavailable','on_demand':False}
        self.assertTrue(incomplete_outside_shortlist(outside))
        for change in ({'status':'ready'},{'on_demand':True},{'review_context':{'request_id':1}},
                       {'requested_name':'Opentrons OT-2'}):
            with self.subTest(change=change):self.assertFalse(incomplete_outside_shortlist({**outside,**change}))
