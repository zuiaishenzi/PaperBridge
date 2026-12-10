import hashlib,json,sys,tempfile,unittest
from pathlib import Path
from zipfile import ZipFile
ROOT=Path(__file__).resolve().parents[1];sys.path.insert(0,str(ROOT))
from installer.core import Installer,ADDON,OWNER,discover,verify_payload,write_json,updated_prefs


class InstallerTests(unittest.TestCase):
    def setUp(self):
        self.temp=tempfile.TemporaryDirectory();self.addCleanup(self.temp.cleanup);self.base=Path(self.temp.name)
        self.payload=self.base/'payload';self.root=self.base/'installed';self.profile=self.base/'profile';self.profile.mkdir()
        self.exe=self.base/'Zotero/zotero.exe';self.exe.parent.mkdir();self.exe.write_bytes(b'fixture')
        self.prefs=b'user_pref("unrelated.setting", "keep");\r\n';(self.profile/'prefs.js').write_bytes(self.prefs)
        self.user_data=self.profile/'paperbridge';(self.user_data/'cache').mkdir(parents=True)
        (self.user_data/'settings.json').write_bytes(b'{"encrypted_key":"ciphertext-do-not-decrypt","model":"configured"}')
        (self.user_data/'cache/one.json').write_bytes(b'cached translation')
        self.make_payload('1.0.20')

    def make_payload(self,version):
        self.payload.mkdir(exist_ok=True);(self.payload/'zotero').mkdir(exist_ok=True)
        write_json(self.payload/'zotero/manifest.json',{'version':version,'applications':{'zotero':{'id':ADDON}}})
        (self.payload/'module.py').write_text('public engine code',encoding='utf-8')
        manifest={p.relative_to(self.payload).as_posix():hashlib.sha256(p.read_bytes()).hexdigest() for p in self.payload.rglob('*') if p.is_file() and p.name!='bundle-manifest.json'}
        write_json(self.payload/'bundle-manifest.json',manifest)

    def configure(self,release):
        version=json.loads((release/'zotero/manifest.json').read_text())['version']
        with ZipFile(release/f'paperbridge-zotero-{version}.xpi','w') as z:
            z.write(release/'zotero/manifest.json','manifest.json')
            z.writestr('runtime.json',json.dumps({'engine_root':str(release),'python':str(release/'pythonw.exe')}))

    def installer(self,**kwargs):
        options=dict(running_check=lambda:False,configure=self.configure,validate=lambda *_:None,log=lambda _:None);options.update(kwargs)
        return Installer(self.payload,self.root,self.profile,self.exe,**options)

    def snapshot(self):return {p.relative_to(self.user_data).as_posix():p.read_bytes() for p in self.user_data.rglob('*') if p.is_file()}

    def test_first_install_and_upgrade_preserve_ciphertext_cache_and_unrelated_prefs(self):
        before=self.snapshot();first=self.installer().install();old=Path(first['engine_root'])
        cache=old/'.runtime/layout-cache-v062';cache.mkdir(parents=True);(cache/'page.json').write_text('layout')
        (self.profile/'user.js').write_text('user_pref("extensions.paperbridge.engineRoot", "old");\nuser_pref("other", 5);\n')
        self.make_payload('1.0.21');second=self.installer().install()
        self.assertFalse(old.exists());self.assertEqual(second['removed_versions'],['1.0.20'])
        self.assertEqual(self.snapshot(),before)
        self.assertIn(self.prefs,(self.profile/'prefs.js').read_bytes())
        self.assertIn('user_pref("other", 5);',(self.profile/'user.js').read_text())
        self.assertEqual((Path(second['engine_root'])/'.runtime/layout-cache-v062/page.json').read_text(),'layout')
        from installer.addon_stage import decode
        staged=decode((self.profile/'addonStartup.json.lz4').read_bytes())
        self.assertIn(ADDON,staged['app-profile']['staged'])
        self.assertTrue((self.profile/'extensions/staged'/(ADDON+'.xpi')).exists())
        self.assertNotIn('extensions.autoDisableScopes',(self.profile/'prefs.js').read_text())

    def test_failed_engine_verification_keeps_previous_install(self):
        first=self.installer().install();plugin=self.profile/'extensions'/(ADDON+'.xpi')
        before=(plugin.read_bytes(),(self.profile/'prefs.js').read_bytes(),self.snapshot())
        self.make_payload('1.0.21')
        def fail(*_):raise RuntimeError('synthetic health failure')
        with self.assertRaisesRegex(RuntimeError,'health failure'):self.installer(validate=fail).install()
        self.assertTrue(Path(first['engine_root']).exists())
        self.assertEqual(before,(plugin.read_bytes(),(self.profile/'prefs.js').read_bytes(),self.snapshot()))

    def test_switch_failure_restores_plugin_and_prefs(self):
        from unittest.mock import patch
        import installer.core as core
        self.installer().install();plugin=self.profile/'extensions'/(ADDON+'.xpi');prefs=self.profile/'prefs.js'
        startup=self.profile/'addonStartup.json.lz4';pending=self.profile/'extensions/staged'/(ADDON+'.xpi')
        before=(plugin.read_bytes(),prefs.read_bytes(),(self.root/'installation.json').read_bytes(),startup.read_bytes(),pending.read_bytes())
        self.make_payload('1.0.21');real=core.write_json
        def fail(path,value):
            if Path(path).name=='installation.json':raise OSError('injected commit failure')
            return real(path,value)
        with patch.object(core,'write_json',fail),self.assertRaisesRegex(OSError,'commit failure'):self.installer().install()
        self.assertEqual(before,(plugin.read_bytes(),prefs.read_bytes(),(self.root/'installation.json').read_bytes(),startup.read_bytes(),pending.read_bytes()))
        self.assertFalse((self.root/'transaction.json').exists())

    def test_other_profile_prevents_old_engine_cleanup(self):
        first=self.installer().install();old=Path(first['engine_root']);state=json.loads((self.root/'installation.json').read_text())
        state['profiles'][str(self.base/'second-profile')]=str(old);write_json(self.root/'installation.json',state)
        self.make_payload('1.0.21');self.installer().install();self.assertTrue(old.exists())

    def test_user_added_files_and_unmanaged_versions_are_never_deleted(self):
        first=self.installer().install();old=Path(first['engine_root']);(old/'my-paper.pdf').write_bytes(b'user paper')
        manual=self.root/'versions/manual';manual.mkdir();(manual/'keep.txt').write_text('manual')
        self.make_payload('1.0.21');self.installer().install()
        self.assertEqual((old/'my-paper.pdf').read_bytes(),b'user paper');self.assertTrue(manual.exists())

    def test_running_zotero_blocks_before_any_write(self):
        with self.assertRaisesRegex(RuntimeError,'关闭所有 Zotero'):self.installer(running_check=lambda:True).install()
        self.assertFalse(self.root.exists())

    def test_tampered_and_traversal_payloads_rejected(self):
        (self.payload/'module.py').write_text('changed')
        with self.assertRaises(ValueError):verify_payload(self.payload)
        write_json(self.payload/'bundle-manifest.json',{'../escape':'0'*64})
        with self.assertRaisesRegex(ValueError,'越界'):verify_payload(self.payload)

    def test_profile_discovery_relative_absolute_and_default(self):
        roaming=self.base/'roaming';base=roaming/'Zotero/Zotero';(base/'Profiles/one').mkdir(parents=True)
        other=self.base/'absolute';other.mkdir()
        (base/'profiles.ini').write_text('[Profile0]\nName=one\nIsRelative=1\nPath=Profiles/one\n[Profile1]\nName=other\nIsRelative=0\nPath='+str(other)+'\nDefault=1\n')
        found=discover(roaming,candidates=[self.exe]);self.assertEqual(found['profiles'][0]['path'],str(other.resolve()))
        self.assertEqual(found['zotero'],[str(self.exe.resolve())])
        self.assertEqual(found['install_root'],str(self.exe.resolve().parent/'PaperBridge'))

    def test_missing_zotero_has_no_c_drive_default(self):
        self.assertEqual(discover(self.base/'roaming',candidates=[])['install_root'],'')

    def test_engine_can_install_in_dedicated_zotero_child(self):
        item=self.installer();item.root=self.exe.parent/'PaperBridge'
        result=item.install()
        self.assertTrue(Path(result['engine_root']).is_relative_to(item.root))
        self.assertEqual(self.exe.read_bytes(),b'fixture')

    def test_other_app_directories_and_app_ancestor_are_rejected(self):
        for root in (self.exe.parent,self.exe.parent/'other',self.exe.parent.parent):
            with self.subTest(root=root):
                item=self.installer();item.root=root
                with self.assertRaisesRegex(ValueError,'不能覆盖'):item.install()

    def test_single_quoted_user_overrides_update_without_touching_other_settings(self):
        data=b"\xef\xbb\xbfuser_pref('extensions.paperbridge.engineRoot', 'old');\r\nuser_pref('another.key', 'keep');\r\n"
        result=updated_prefs(data,self.root,append=False)
        self.assertTrue(result.startswith(b'\xef\xbb\xbf'))
        self.assertNotIn(b"'old'",result)
        self.assertIn(b"user_pref('another.key', 'keep');\r\n",result)

    def test_install_inside_profile_is_rejected(self):
        item=self.installer();item.root=self.profile/'engine'
        with self.assertRaises(ValueError):item.install()

    def test_recover_interrupted_profile_switch(self):
        first=self.installer().install();prefs=self.profile/'prefs.js';before=prefs.read_bytes()
        backup=self.root/'backups/interrupted';backup.mkdir();(backup/'0.bak').write_bytes(before)
        write_json(self.root/'transaction.json',{'owner':OWNER,'phase':'switching','profile':str(self.profile),'backup':'backups/interrupted','files':[{'target':str(prefs),'existed':True,'backup':'0.bak'}]})
        prefs.write_text('interrupted');self.installer().recover();self.assertEqual(before,prefs.read_bytes())


if __name__=='__main__':unittest.main()
