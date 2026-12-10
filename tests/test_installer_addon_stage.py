import sys,unittest
from pathlib import Path
ROOT=Path(__file__).resolve().parents[1];sys.path.insert(0,str(ROOT))
from installer.addon_stage import encode,decode,stage_state,ADDON


class AddonStageTests(unittest.TestCase):
    def test_codec_roundtrip_short_and_long_values(self):
        for length in (0,1,15,270,4096):
            value={'unicode':'中文','padding':'x'*length}
            self.assertEqual(decode(encode(value)),value)

    def test_only_paperbridge_is_staged_other_addons_are_preserved(self):
        value={'app-profile':{'path':'old','addons':{'other@addon':{'enabled':True}},'staged':{'another@addon':{'seen':True}}},'system':{'keep':7}}
        updated=decode(stage_state(encode(value),Path('profile')))
        self.assertEqual(updated['system'],value['system'])
        self.assertEqual(updated['app-profile']['addons'],value['app-profile']['addons'])
        self.assertEqual(updated['app-profile']['staged']['another@addon'],{'seen':True})
        self.assertFalse(updated['app-profile']['staged'][ADDON]['userDisabled'])

    def test_corrupt_state_rejected(self):
        for value in (b'bad',encode({})[:-1],encode({})[:9]):
            with self.assertRaises(ValueError):decode(value)
