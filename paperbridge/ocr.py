"""Isolate OCR in a cancellable subprocess; cache recognized text locally."""
import hashlib
import json
import subprocess
import sys
import tempfile
import time
from pathlib import Path
from .config import ROOT, DATA
from .llm import check_cancel

def recognize_layout(png,cancel=None,timeout=90):
    directory=DATA/'ocr-cache';directory.mkdir(parents=True,exist_ok=True)
    digest=hashlib.sha256(png).hexdigest()
    cache=directory/(digest+'-layout.json')
    if cache.exists():return json.loads(cache.read_text(encoding='utf-8'))
    with tempfile.TemporaryDirectory(prefix='paperbridge-ocr-') as temp:
        image=Path(temp)/'image.png';out=Path(temp)/'result.json'
        image.write_bytes(png)
        creation=getattr(subprocess,'CREATE_NO_WINDOW',0)
        process=subprocess.Popen([sys.executable,str(ROOT/'tools'/'ocr_worker.py'),str(image),str(out)],
                                 stdout=subprocess.DEVNULL,stderr=subprocess.DEVNULL,creationflags=creation)
        started=time.monotonic()
        try:
            while process.poll() is None:
                check_cancel(cancel)
                if time.monotonic()-started>timeout:raise RuntimeError('本地 OCR 超时，已保留原图。')
                time.sleep(.1)
            if not out.exists():raise RuntimeError('本地 OCR 未启动；请运行 install.cmd 安装 rapidocr 和 onnxruntime。')
            result=json.loads(out.read_text(encoding='utf-8'))
            if result.get('error'):raise RuntimeError(result['error'])
            check_cancel(cancel)
            cache.write_text(json.dumps(result,ensure_ascii=False),encoding='utf-8')
            return result
        finally:
            if process.poll() is None:process.kill()
            process.wait()

def recognize(png,cancel=None,timeout=90):
    text=recognize_layout(png,cancel,timeout).get('text','').strip()
    if not text:raise RuntimeError('本地 OCR 未识别到文字，请检查图像质量或改用视觉模型。')
    return text
