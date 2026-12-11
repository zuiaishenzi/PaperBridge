import hashlib
import json
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch
from tools import publish_github as publisher


class PublisherTests(unittest.TestCase):
    def test_existing_identical_release_can_update_auxiliary_main_without_replacing_assets(self):
        with tempfile.TemporaryDirectory() as temp:
            root=Path(temp);(root/'zotero').mkdir();(root/'dist').mkdir();source=root/'output/public-source-1.0.33';source.mkdir(parents=True)
            (source/'Clean-Zotero-PaperBridge.bat').write_text('fixture')
            (root/'zotero/manifest.json').write_text(json.dumps({'version':'1.0.33'}));(root/'THIRD_PARTY_SOURCE_INDEX.json').write_text(json.dumps({'sources':[]}))
            exe=root/'dist/PaperBridge-Setup-1.0.33-Windows-x64.exe';exe.write_bytes(b'fixture')
            release={'draft':False,'html_url':'https://github.com/example/release','assets':[{'digest':'sha256:'+hashlib.sha256(b'fixture').hexdigest()}]};calls=[]
            def execute(argv,**kw):calls.append([str(a) for a in argv]);return SimpleNamespace(returncode=0)
            def capture(argv,**kw):
                argv=[str(a) for a in argv];calls.append(argv)
                if argv[:3]==['gh','api','user']:return json.dumps({'login':'zuiaishenzi','id':1})
                if 'remote.origin.url' in argv:return 'https://github.com/zuiaishenzi/PaperBridge.git'
                if 'diff' in argv:return 'Clean-Zotero-PaperBridge.bat'
                return 'commit'
            def process(argv,**kw):return SimpleNamespace(returncode=0,stdout=json.dumps(release) if 'api' in argv else '')
            with patch.object(publisher,'ROOT',root),patch.object(publisher,'migrate_legacy_releases'),patch.object(publisher,'verify_installer'),patch.object(publisher,'ensure_gh',return_value=Path('gh')),patch.object(publisher.shutil,'which',return_value='git'),patch.object(publisher,'run',side_effect=execute),patch.object(publisher,'capture',side_effect=capture),patch.object(publisher.subprocess,'run',side_effect=process),patch('sys.argv',['publish_github.py']):publisher.main()
            self.assertTrue(any('HEAD:refs/heads/main' in c for c in calls))
            self.assertFalse(any(c[:2]==['gh','release'] for c in calls))
            self.assertFalse(any('source-v1.0.33' in ' '.join(c) for c in calls))

    def test_legacy_attachments_removed_only_after_source_mirror_and_notes(self):
        with tempfile.TemporaryDirectory() as temp:
            root=Path(temp);checkout=root/'checkout';checkout.mkdir();(root/'output/third-party-sources').mkdir(parents=True)
            data=b'corresponding source fixture';name='source.tar.gz'
            (root/'output/third-party-sources'/name).write_bytes(data)
            index={'sources':[{'file':name,'sha256':hashlib.sha256(data).hexdigest()}]}
            (checkout/'THIRD_PARTY_SOURCE_INDEX.json').write_text(json.dumps(index))
            release={'tag_name':'v1.0.29','draft':False,'body':'original notices','assets':[
                {'name':'PaperBridge-Setup-1.0.29-Windows-x64.exe','id':1,'state':'uploaded'},
                {'name':'old-component.zip','id':2,'state':'uploaded'}]};calls=[]
            def git(*args,captured=False):
                calls.append(['git',*args])
                return 'source.tar.gz' if args[0]=='diff' else ''
            def run(argv,**kw):calls.append([str(a) for a in argv])
            with patch.object(publisher,'ROOT',root),patch.object(publisher,'capture',return_value=json.dumps([release])),patch.object(publisher,'run',side_effect=run):
                publisher.migrate_legacy_releases('gh',git,checkout)
            pushed=next(i for i,c in enumerate(calls) if 'HEAD:refs/heads/source-v1.0.29' in c)
            edited=next(i for i,c in enumerate(calls) if c[:3]==['gh','release','edit'])
            deleted=next(i for i,c in enumerate(calls) if 'DELETE' in c)
            self.assertLess(pushed,edited);self.assertLess(edited,deleted)
            self.assertTrue(calls[deleted][-1].endswith('/assets/2'))
            self.assertFalse(any(c[-1].endswith('/assets/1') for c in calls))
            (root/'output/third-party-sources'/name).unlink();calls.clear()
            with patch.object(publisher,'ROOT',root),patch.object(publisher,'capture',return_value=json.dumps([release])),patch.object(publisher,'run',side_effect=run):
                with self.assertRaises(FileNotFoundError):publisher.migrate_legacy_releases('gh',git,checkout)
            self.assertFalse(any('DELETE' in c for c in calls))

    def test_only_installer_is_uploaded_after_source_and_published_after_hash_check(self):
        with tempfile.TemporaryDirectory() as temp:
            root=Path(temp);(root/'zotero').mkdir();(root/'dist').mkdir();(root/'output/public-source-1.0.30').mkdir(parents=True)
            (root/'zotero/manifest.json').write_text(json.dumps({'version':'1.0.30'}))
            (root/'THIRD_PARTY_SOURCE_INDEX.json').write_text(json.dumps({'sources':[]}))
            exe=root/'dist/PaperBridge-Setup-1.0.30-Windows-x64.exe';exe.write_bytes(b'fixture')
            digest='sha256:'+hashlib.sha256(b'fixture').hexdigest();calls=[]
            def execute(argv,**kw):calls.append([str(a) for a in argv]);return SimpleNamespace(returncode=0)
            def capture(argv,**kw):
                argv=[str(a) for a in argv];calls.append(argv)
                if argv[:3]==['gh','api','user']:return json.dumps({'login':'zuiaishenzi','id':131264608})
                if argv[:2]==['gh','api']:return json.dumps({'assets':[{'name':exe.name,'digest':digest,'size':7}]})
                if 'remote.origin.url' in argv:return 'https://github.com/zuiaishenzi/PaperBridge.git'
                if 'diff' in argv:return 'README.md'
                if 'rev-parse' in argv:return 'commit-sha'
                return ''
            def process(argv,**kw):
                return SimpleNamespace(returncode=0 if 'auth' in argv else 1,stdout='')
            with patch.object(publisher,'ROOT',root),patch.object(publisher,'migrate_legacy_releases'),patch.object(publisher,'verify_installer'),patch.object(publisher,'ensure_gh',return_value=Path('gh')),patch.object(publisher.shutil,'which',return_value='git'),patch.object(publisher,'run',side_effect=execute),patch.object(publisher,'capture',side_effect=capture),patch.object(publisher.subprocess,'run',side_effect=process),patch('sys.argv',['publish_github.py']):
                publisher.main()
            uploads=[c for c in calls if c[:3]==['gh','release','upload']]
            self.assertEqual(len(uploads),1);self.assertEqual(uploads[0][4],str(exe))
            source_push=next(i for i,c in enumerate(calls) if 'HEAD:refs/heads/source-v1.0.30' in c)
            upload=next(i for i,c in enumerate(calls) if c[:3]==['gh','release','upload'])
            published=next(i for i,c in enumerate(calls) if '--draft=false' in c)
            self.assertLess(source_push,upload);self.assertLess(upload,published)
            self.assertFalse(any('--clobber' in c or '--force' in c for c in calls))


if __name__=='__main__':unittest.main()
