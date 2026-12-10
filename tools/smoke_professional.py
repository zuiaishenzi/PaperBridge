"""Exercise the actual neural kernel with a local fake LLM, no real credentials."""
import json
import re
import sys
import threading
from http.server import BaseHTTPRequestHandler,ThreadingHTTPServer
from pathlib import Path
ROOT=Path(__file__).resolve().parents[1]
sys.path[:0]=[str(ROOT),str(ROOT/'.deps')]
import pymupdf as fitz
from paperbridge.config import DEFAULTS
from paperbridge.llm import Translator
from paperbridge.pdf import run

directory=ROOT/'output/diagnostics/professional-smoke';directory.mkdir(parents=True,exist_ok=True)
source=directory/'source.pdf';doc=fitz.open();p=doc.new_page(width=600,height=800)
p.insert_text((40,75),'Robotic Contact Mechanics',fontsize=18)
p.insert_textbox(fitz.Rect(40,105,560,180),'This paper studies contact mechanics and stable robotic manipulation. '
    'Accurate force estimation helps robots to grasp objects safely. The experiment compares several force levels.',fontsize=11)
p.insert_text((210,220),'F = m a (1)',fontsize=12)
p.insert_textbox(fitz.Rect(40,260,560,345),'The following paragraph explains how contact force supports stable grasping. '
    'The force measurements provide useful information for robotic control and manipulation.',fontsize=11)
for y in (390,420,450,480):p.draw_line((40,y),(280,y))
for x in (40,160,280):p.draw_line((x,390),(x,480))
for i,(a,b) in enumerate((('Load','Force'),('1.0','2.0'),('2.0','4.0'))):
    p.insert_text((50,410+i*30),a,fontsize=10);p.insert_text((170,410+i*30),b,fontsize=10)
p.insert_text((40,650),'References',fontsize=12)
p.insert_text((40,685),'[1] ReferenceSentinel. Original English title. 2020.',fontsize=10)
doc.save(source);doc.close()
requests=[]
class Handler(BaseHTTPRequestHandler):
    def log_message(self,*_):pass
    def do_POST(self):
        data=json.loads(self.rfile.read(int(self.headers['Content-Length'])))
        text=data['messages'][1]['content'];requests.append(text)
        if '## Here is the input:' in text:
            items=json.loads(text.split('## Here is the input:')[-1].strip())
            output=json.dumps([{'id':r['id'],'output':'离线测试译文：机器人接触力学与稳定抓握。'+r['input']} for r in items],ensure_ascii=False)
        else:output='机器人接触力学。'+text.split('Now translate the following text:')[-1].strip()
        body=json.dumps({'choices':[{'message':{'content':output},'finish_reason':'stop'}]},ensure_ascii=False).encode()
        self.send_response(200);self.send_header('Content-Length',str(len(body)));self.end_headers();self.wfile.write(body)
server=ThreadingHTTPServer(('127.0.0.1',0),Handler)
threading.Thread(target=server.serve_forever,daemon=True).start()
try:
    conf={**DEFAULTS,'engine':'babeldoc','base_url':f'http://127.0.0.1:{server.server_port}/v1','model':'local-smoke',
          'api_key':'local-placeholder','output_dir':str(directory),'cache_dir':str(directory/f'cache-{server.server_port}'),'mode':'both'}
    report=run(source,conf,Translator(conf),lambda d,t,m:print(m,flush=True))
    assert requests and not any('ReferenceSentinel' in text for text in requests)
    with fitz.open(report['outputs']['chinese']) as mono,fitz.open(source) as original:
        assert len(mono)==1
        assert len(re.findall(r'[\u4e00-\u9fff]',mono[0].get_text()))>20
        assert 'ReferenceSentinel' in mono[0].get_text()
        for box in (fitz.Rect(40,640,540,700),fitz.Rect(40,390,280,480)):
            assert mono[0].get_pixmap(clip=box).samples==original[0].get_pixmap(clip=box).samples
    (directory/'validation.json').write_text(json.dumps({'engine':report['engine_versions'],'requests':len(requests),
        'references_not_sent':True,'protected_pixels_equal':True,'outputs':report['outputs']},indent=2),encoding='utf-8')
    print('Actual BabelDOC neural/translation/typesetting pipeline verified.',flush=True)
finally:server.shutdown();server.server_close()
