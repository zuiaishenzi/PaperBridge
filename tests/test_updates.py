import copy
import hashlib
import json
import shutil
import sys
import unittest
from pathlib import Path
from unittest.mock import patch
from zipfile import ZipFile,ZIP_DEFLATED
ROOT=Path(__file__).resolve().parents[1];sys.path[:0]=[str(ROOT),str(ROOT/'tests')]
from test_installer import InstallerTests
from installer.core import write_json
from installer.updates import repository,version,validate_manifest,validate_url,Github,prepare_payload
from tools.build_update_release import build


class UpdateTests(unittest.TestCase):
    def setUp(self):
        self.fixture=InstallerTests();self.fixture.setUp();self.addCleanup(self.fixture.doCleanups)
        self.base=self.fixture.base;self.stage=self.fixture.payload
        (self.stage/'installer').mkdir();(self.stage/'installer/cli.py').write_text('installer code')
        (self.stage/'setup_portable.py').write_text('portable code')
        (self.stage/'PaperBridge-Update.exe').write_bytes(b'MZ-fixture-updater')
        for name,data in {'.runtime/python/library.bin':b'python'*400,'.runtime/pdf2zh/library.bin':b'package'*800,
            '.runtime/pdf2zh/pyvenv.cfg':b'include-system-site-packages = false\n',
            '.runtime/babeldoc-home/model.bin':bytes(range(256))*200}.items():
            p=self.stage/name;p.parent.mkdir(parents=True,exist_ok=True);p.write_bytes(data)
        self.set_version('1.0.27');self.old_release=self.base/'old-release'
        self.old_manifest=build(self.stage,self.old_release,log=lambda _:None)
        self.current=Path(self.fixture.installer().install()['engine_root'])
        # Setup rewrites only this known generated config, outside the original
        # pristine hash. It must not force a full package download every time.
        (self.current/'.runtime/pdf2zh/pyvenv.cfg').write_text('home = D:/old-machine/Python\n')
        self.before=self.fixture.snapshot();self.set_version('1.0.28')
        self.release=self.base/'new-release'
        self.manifest=build(self.stage,self.release,self.old_release/'paperbridge-release.json',log=lambda _:None)
        self.hits=[]

    def set_version(self,v):
        self.fixture.make_payload(v)
        hashes={p.relative_to(self.stage).as_posix():hashlib.sha256(p.read_bytes()).hexdigest()
                for p in self.stage.rglob('*') if p.is_file() and p.name!='bundle-manifest.json'}
        write_json(self.stage/'bundle-manifest.json',hashes)

    def download(self,row,target):
        self.hits.append(row['asset'])
        source=next(p/row['asset'] for p in (self.release,self.old_release) if (p/row['asset']).exists())
        shutil.copyfile(source,target)

    def prepare(self):return prepare_payload(self.manifest,self.current,self.base/'work/payload',self.download,lambda _:None)

    def test_incremental_upgrade_preserves_keys_caches_and_removes_old_only_after_validation(self):
        result=self.prepare();self.assertEqual(result['components'],['application']);self.assertGreater(result['reused_files'],2)
        self.assertEqual(len(self.hits),1)
        self.assertEqual((Path(result['payload'])/'.runtime/pdf2zh/pyvenv.cfg').read_bytes(),b'include-system-site-packages = false\n')
        self.assertEqual(self.fixture.snapshot(),self.before);self.assertTrue(self.current.exists())
        self.fixture.payload=Path(result['payload'])
        def validate(path,v):self.assertTrue(self.current.exists());self.assertEqual(v,'1.0.28')
        installed=self.fixture.installer(validate=validate).install()
        receipt=json.loads((Path(installed['engine_root'])/'installed-by-paperbridge.json').read_text())
        host=Path(receipt['update_host']);self.assertEqual(host.parent,self.fixture.root/'update-host')
        self.assertFalse(host.is_relative_to(Path(installed['engine_root'])))
        self.assertEqual(host.read_bytes(),b'MZ-fixture-updater')
        self.assertFalse(self.current.exists());self.assertEqual(installed['removed_versions'],['1.0.27'])
        self.assertEqual(self.fixture.snapshot(),self.before)

    def test_failed_new_engine_validation_keeps_old_plugin_engine_and_secrets(self):
        result=self.prepare();self.fixture.payload=Path(result['payload'])
        plugin=self.fixture.profile/'extensions/paperbridge@local.translate.xpi';before=plugin.read_bytes()
        def fail(*_):raise RuntimeError('engine failed')
        with self.assertRaisesRegex(RuntimeError,'engine failed'):self.fixture.installer(validate=fail).install()
        self.assertTrue(self.current.exists());self.assertEqual(plugin.read_bytes(),before);self.assertEqual(self.fixture.snapshot(),self.before)

    def test_corrupt_local_runtime_downloads_its_original_release_component(self):
        (self.current/'.runtime/python/library.bin').write_bytes(b'corrupt')
        result=self.prepare();self.assertEqual(result['components'],['application','python'])
        self.assertEqual(self.manifest['components']['python']['tag'],'v1.0.27')
        self.assertEqual((Path(result['payload'])/'.runtime/python/library.bin').read_bytes(),b'python'*400)

    def test_windows_config_line_endings_do_not_force_package_download(self):
        (self.stage/'.runtime/pdf2zh/pyvenv.cfg').write_bytes(b'include-system-site-packages = false\r\n')
        self.set_version('1.0.28')
        self.manifest=build(self.stage,self.release,self.old_release/'paperbridge-release.json',log=lambda _:None)
        result=self.prepare();self.assertEqual(result['components'],['application'])
        self.assertEqual((Path(result['payload'])/'.runtime/pdf2zh/pyvenv.cfg').read_bytes(),b'include-system-site-packages = false\r\n')

    def test_download_interruption_does_not_modify_installed_files(self):
        old=(self.current/'module.py').read_bytes()
        def fail(*_):raise OSError('interrupted')
        with self.assertRaisesRegex(OSError,'interrupted'):prepare_payload(self.manifest,self.current,self.base/'work/payload',fail,lambda _:None)
        self.assertEqual((self.current/'module.py').read_bytes(),old);self.assertEqual(self.fixture.snapshot(),self.before)

    def test_host_deployment_failure_keeps_old_plugin_and_profile(self):
        (self.stage/'PaperBridge-Update.exe').write_bytes(b'MZ-new-helper')
        self.set_version('1.0.28')
        from installer import core
        original=core.atomic;plugin=self.fixture.profile/'extensions/paperbridge@local.translate.xpi';before=plugin.read_bytes()
        def fail(path,data):
            if Path(path).parent.name=='update-host':raise PermissionError('host write denied')
            return original(path,data)
        with patch.object(core,'atomic',fail),self.assertRaises(PermissionError):self.fixture.installer().install()
        self.assertTrue(self.current.exists());self.assertEqual(plugin.read_bytes(),before);self.assertEqual(self.fixture.snapshot(),self.before)

    def test_wrong_download_hash_is_rejected(self):
        def wrong(row,target):target.write_bytes(b'wrong bytes')
        with self.assertRaisesRegex(ValueError,'校验失败'):prepare_payload(self.manifest,self.current,self.base/'work/payload',wrong,lambda _:None)

    def test_extra_or_traversing_component_files_are_rejected(self):
        row=self.manifest['components']['application'];original=self.release/row['asset']
        forged=self.base/'forged.zip'
        with ZipFile(original) as source,ZipFile(forged,'w',ZIP_DEFLATED) as target:
            for entry in source.infolist():target.writestr(entry,source.read(entry))
            target.writestr('../outside.txt','escape')
        row.update(sha256=hashlib.sha256(forged.read_bytes()).hexdigest(),size=forged.stat().st_size)
        def fetch(_,target):shutil.copyfile(forged,target)
        with self.assertRaisesRegex(ValueError,'额外文件'):prepare_payload(self.manifest,self.current,self.base/'work/payload',fetch,lambda _:None)
        self.assertFalse((self.base/'work/outside.txt').exists())

    def test_repository_version_and_transport_validation(self):
        self.assertEqual(repository('https://github.com/test-owner/PaperBridge.git/'),'test-owner/PaperBridge')
        for value in ('','https://example.com/a/b','a/../x','a/b?token=secret'):
            with self.assertRaises(ValueError):repository(value)
        self.assertGreater(version('1.0.28'),version('1.0.9'))
        for url in ('http://github.com/a/b','https://github.com.evil.test/a','https://user:password@github.com/a','https://github.com:444/a'):
            with self.assertRaises(ValueError):validate_url(url)

    def test_manifest_protocol_identity_and_windows_aliases(self):
        for change in ({'schema':2},{'platform':'linux'},{'addon_id':'wrong'}):
            bad=copy.deepcopy(self.manifest);bad.update(change)
            with self.assertRaises(ValueError):validate_manifest(bad)
        for name in ('../outside','C:/outside','module.py.','CON.txt','x\\y','MODULE.PY'):
            bad=copy.deepcopy(self.manifest);bad['files'][name]=dict(bad['files']['module.py'])
            with self.assertRaises(ValueError):validate_manifest(bad)

    def test_github_release_tag_and_asset_binding(self):
        client=Github('owner/repo');release={'tag_name':'v1.0.28','assets':[{'name':'paperbridge-release.json',
             'browser_download_url':'https://github.com/owner/repo/releases/download/v1.0.28/paperbridge-release.json'}]}
        self.assertIn('/owner/repo/',client.asset_url(release,'paperbridge-release.json'))
        self.assertIn('/owner/repo/',Github('OWNER/Repo').asset_url(release,'paperbridge-release.json'))
        release['assets'][0]['browser_download_url']='https://github.com/other/repo/releases/download/v1.0.28/paperbridge-release.json'
        with self.assertRaises(ValueError):client.asset_url(release,'paperbridge-release.json')
        with patch.object(client,'json',return_value={'tag_name':'v1.0.29','assets':[]}):
            with self.assertRaisesRegex(ValueError,'标签'):client.release('v1.0.28')


if __name__=='__main__':unittest.main()
