"""Register only this XPI in Gecko's pending-install state, without prefs changes."""
import json
import struct

MAGIC=b'mozLz40\0'
ADDON='paperbridge@local.translate'


def decode(data):
    if not data.startswith(MAGIC) or len(data)<12:raise ValueError('Zotero 插件启动状态格式不受支持')
    expected=struct.unpack_from('<I',data,8)[0]
    if expected>64*1024*1024:raise ValueError('Zotero 插件启动状态过大')
    block=data[12:];out=bytearray();position=0
    def length(value):
        nonlocal position
        if value==15:
            while True:
                if position>=len(block):raise ValueError('插件启动状态损坏')
                extra=block[position];position+=1;value+=extra
                if extra!=255:break
        return value
    while position<len(block):
        token=block[position];position+=1;size=length(token>>4)
        if position+size>len(block) or len(out)+size>expected:raise ValueError('插件启动状态损坏')
        out.extend(block[position:position+size]);position+=size
        if position==len(block):break
        if position+2>len(block):raise ValueError('插件启动状态损坏')
        offset=struct.unpack_from('<H',block,position)[0];position+=2
        if offset==0 or offset>len(out):raise ValueError('插件启动状态损坏')
        size=length(token&15)+4
        if len(out)+size>expected:raise ValueError('插件启动状态长度无效')
        for _ in range(size):out.append(out[-offset])
    if len(out)!=expected:raise ValueError('插件启动状态长度不一致')
    value=json.loads(out)
    if not isinstance(value,dict):raise ValueError('插件启动状态不是对象')
    return value


def encode(value):
    data=json.dumps(value,ensure_ascii=False,separators=(',',':')).encode('utf-8')
    # A legal LZ4 literal-only block. Startup state is small; no external codec.
    block=bytearray([min(len(data),15)<<4]);left=len(data)-15
    if left>=0:
        while left>=255:block.append(255);left-=255
        block.append(left)
    block.extend(data)
    return MAGIC+struct.pack('<I',len(data))+block


def stage_state(previous,profile):
    state=decode(previous) if previous else {}
    location=state.setdefault('app-profile',{'addons':{}})
    location['path']=str(profile/'extensions')
    location.setdefault('staged',{})[ADDON]={'userDisabled':False,'seen':True,'foreignInstall':False}
    return encode(state)
