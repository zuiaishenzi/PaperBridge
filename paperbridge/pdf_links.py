"""Move citation hit boxes with visible text, preserving PDF destinations."""
import re
import unicodedata
from collections import defaultdict
from difflib import SequenceMatcher
import pymupdf as fitz

CITATION = re.compile(r'[\[［]\s*\d+(?:\s*[,，;；\-–—]\s*\d+)*\s*[\]］]')
NUMBER=r'(?:\d+(?:\.\d+)*|[A-Z]\d+(?:\.\d+)*)'
OUTLINE=r'(?:'+NUMBER+r'|[IVXLCDM]+(?:-[A-Z]\d*)?)'
REFERENCES=[
    ('figure',re.compile(r'(?:Figures?|Figs?\.?|图)\s*('+NUMBER+r')',re.I)),
    ('figure',re.compile(r'(?:如|见)\s*('+NUMBER+r')(?=[a-z]\s*所示)',re.I)),
    ('table',re.compile(r'(?<![A-Za-z])(?:Tables?|表)\s*('+OUTLINE+r')(?![A-Za-z0-9])',re.I)),
    ('equation',re.compile(r'(?:Equations?|Eqs?\.?|公式|方程|式)\s*\(?\s*(\d+(?:\.\d+)*[a-z]?)\s*\)?',re.I)),
    ('section',re.compile(r'(?:Sections?|Sects?\.?|Secs?\.?)\s*('+OUTLINE+r')(?![A-Za-z0-9])',re.I)),
    ('section',re.compile(r'第\s*('+OUTLINE+r')\s*[节章]')),
    ('appendix',re.compile(r'(?:Appendix|Appendices|附录)\s*([A-Z])',re.I)),
    ('algorithm',re.compile(r'(?:Algorithms?|算法)\s*('+NUMBER+r')',re.I)),
    ('objective',re.compile(r'(?:Objectives?|目标(?:函数)?)\s*('+NUMBER+r')',re.I)),
]
CONTINUATION=re.compile(r'\s*(?:and|or|&|[,;、和与及]|[-–—])\s*\(?\s*('+NUMBER+r')\s*\)?',re.I)

def canonical(text):
    return re.sub(r'[\s\x00-\x1f]+', '', unicodedata.normalize('NFKC', text)).replace('–','-').replace('—','-').replace('，',',')


def compact_chars(chars,keep_lines=False):
    # Word boundaries distinguish an equation suffix (6w) from "6 where".
    # Retain them only for anchor parsing; exact label matching stays compact.
    return [(c,i) for i,(char,_) in enumerate(chars) for c in (char if keep_lines and char.isspace() else canonical(char))]

def visible_chars(page):
    chars=[];seen=set()
    # Text extraction applies Form clipping; texttrace includes clipped-away
    # originals and would restore the stale hotspots we are trying to remove.
    for block in page.get_text('rawdict',flags=fitz.TEXTFLAGS_RAWDICT & ~fitz.TEXT_PRESERVE_IMAGES)['blocks']:
        for line in block.get('lines',[]):
            for span in line['spans']:
                if span.get('alpha',255)==0:continue
                for char in span['chars']:
                    box=fitz.Rect(char['bbox'])
                    if box.is_empty or not box.intersects(page.rect):continue
                    identity=(char['c'],*(round(v,2) for v in box))
                    if identity in seen:continue
                    seen.add(identity)
                    chars.append((char['c'],box))
            chars.append(('\n',None))
    return chars

def bounds(chars,start,end):
    """Keep separate hit boxes when a citation wraps onto the next line."""
    rows=[]
    for _,box in chars[start:end]:
        if box is None:continue
        row=next((r for r in rows if abs((r.y0+r.y1)-(box.y0+box.y1))<max(r.height,box.height)),None)
        if row is None:rows.append(fitz.Rect(box))
        else:row.include_rect(box)
    return rows

def citations(chars):
    compact=compact_chars(chars,keep_lines=True);text=''.join(c for c,_ in compact);anchors=[]
    def add(start,end,key):
        first,last=compact[start][1],compact[end-1][1]+1
        anchors.append((first,last,key,bounds(chars,first,last)))
    for match in CITATION.finditer(text):add(match.start(),match.end(),canonical(match.group()))
    for kind,pattern in REFERENCES:
        for match in pattern.finditer(text):
            add(match.start(),match.end(),kind+':'+match[1].upper())
            end=match.end()
            if kind=='figure':
                panel=re.match(r'\(([a-z])\)',text[end:],re.I)
                if panel:
                    add(end,end+panel.end(),kind+':'+match[1].upper()+'/'+panel[1].upper())
                    end+=panel.end()
                    while following:=re.match(r'\s*(?:and|or|&|[,;、和与及]|[-–—])\s*\(([a-z])\)',text[end:],re.I):
                        add(end+following.start(1)-1,end+following.end(1)+1,kind+':'+match[1].upper()+'/'+following[1].upper())
                        end+=following.end()
            while following:=CONTINUATION.match(text,end):
                add(following.start(1),following.end(1),kind+':'+following[1].upper())
                end=following.end()
            if kind in ('section','table'):
                continuation=re.compile(r'\s*(?:and|or|&|[,;、和与及]|[-–—])\s*('+OUTLINE+r')',re.I)
                while following:=continuation.match(text,end):
                    add(following.start(1),following.end(1),kind+':'+following[1].upper())
                    end=following.end()
    # IEEE commonly links a bare (9d), without an Eq./公式 prefix. Keep it
    # distinct from other mathematical parentheses and prefixed anchors.
    for match in re.finditer(r'\((\d+(?:\.\d+)*[a-z]?)\)',text,re.I):
        first,last=compact[match.start()][1],compact[match.end()-1][1]+1
        if not any(a<last and b>first for a,b,_,_ in anchors):
            add(match.start(),match.end(),'equation:'+match[1].upper())
    # A raised, smaller numeric marker after prose is distinct from a body
    # number or a subscript. Keep its occurrence order, as for [N] citations.
    for match in re.finditer(r'\d+',text):
        first,last=compact[match.start()][1],compact[match.end()-1][1]+1
        if any(a<last and b>first for a,b,_,_ in anchors):continue
        previous=next(((c,r) for c,r in reversed(chars[:first]) if r is not None and c.strip()),None)
        boxes=bounds(chars,first,last)
        if not previous or len(boxes)!=1:continue
        c,base=previous;marker=boxes[0]
        if not (c.isalpha() or c in ')]）'):continue
        if (marker.height<base.height*.86 and
                marker.y1<base.y1-base.height*.12 and
                -.5<=marker.x0-base.x1<=base.height*.7):
            anchors.append((first,last,'footnote:'+match.group(),boxes))
    return sorted(anchors,key=lambda c:c[0])


def unique_span(chars,label,start=0,end=None):
    compact=compact_chars(chars[start:end]);text=''.join(c for c,_ in compact)
    pattern=re.escape(label)
    if label[:1].isdigit():pattern=r'(?<!\d)'+pattern
    if label[-1:].isdigit():pattern+=r'(?!\d)'
    matches=list(re.finditer(pattern,text)) if label else []
    if len(matches)!=1:return []
    match=matches[0]
    return bounds(chars,start+compact[match.start()][1],start+compact[match.end()-1][1]+1)

def locate(source_chars,target_chars,source_cites,target_cites,box):
    touched=[i for i,(_,r) in enumerate(source_chars) if r is not None and
             (r & box).get_area() >= r.get_area()*.35]
    if not touched:return []
    first,last=min(touched),max(touched)+1
    source_index=next((i for i,c in enumerate(source_cites) if c[0]<last and c[1]>first),None)
    if source_index is not None:
        # Align the complete sequence to distinguish repeated [N] citations.
        alignment=SequenceMatcher(None,[c[2] for c in source_cites],[c[2] for c in target_cites],autojunk=False)
        key=source_cites[source_index][2]
        source_occurrences=[i for i,c in enumerate(source_cites) if c[2]==key]
        target_occurrences=[i for i,c in enumerate(target_cites) if c[2]==key]
        target_index=None
        if len(source_occurrences)==len(target_occurrences):
            target_index=target_occurrences[source_occurrences.index(source_index)]
        else:
            for a,b,n in alignment.get_matching_blocks():
                if a<=source_index<a+n:target_index=b+source_index-a;break
        if target_index is None:
            matching=[i for i,c in enumerate(target_cites) if c[2]==source_cites[source_index][2]]
            if len(matching)==1:target_index=matching[0]
        if target_index is None:return []
        target=target_cites[target_index]
        # A range may carry different links on its individual numbers.
        label=canonical(''.join(source_chars[i][0] for i in touched))
        matched=unique_span(target_chars,label,target[0],target[1])
        if matched:return matched
        return target[3]
    # DOI/URL and unchanged named anchors: only use unambiguous visible text.
    label=canonical(''.join(source_chars[i][0] for i in touched)).strip('.,;:')
    if len(label)>=3:
        matched=unique_span(target_chars,label)
        if matched:return matched
    # Short affiliation markers may repeat. Match only inside a long unchanged
    # text run (e.g. the author byline), never by the nearest isolated letter.
    a,b=compact_chars(source_chars),compact_chars(target_chars)
    indices=[i for i,(_,original) in enumerate(a) if first<=original<last]
    if not indices:return []
    text_a=''.join(c for c,_ in a);text_b=''.join(c for c,_ in b)
    for x,y,n in SequenceMatcher(None,text_a,text_b,autojunk=False).get_matching_blocks():
        if n>=12 and x<=indices[0] and indices[-1]<x+n:
            return bounds(target_chars,b[y+indices[0]-x][1],b[y+indices[-1]-x][1]+1)
    return []

def copy_link(link,box,offset=0,target_offset=0,document=None):
    kind=link.get('kind')
    if kind not in (fitz.LINK_URI,fitz.LINK_GOTO,fitz.LINK_GOTOR,fitz.LINK_LAUNCH,fitz.LINK_NAMED):return None
    result={k:v for k,v in link.items() if k not in ('xref','id','from')}
    # Named XYZ points are exposed in PDF coordinates, whereas explicit GoTo
    # points use MuPDF coordinates. The new PDF also needs no original name tree.
    if kind==fitz.LINK_NAMED and link.get('page',-1)>=0 and isinstance(link.get('to'),fitz.Point):
        kind=fitz.LINK_GOTO
        point=link['to']
        if document is not None:point=point*document[link['page']].transformation_matrix
        result={'kind':kind,'page':link['page'],'to':point,'zoom':link.get('zoom',0)}
    result['from']=fitz.Rect(box)+(offset,0,offset,0)
    if kind==fitz.LINK_GOTO and isinstance(result.get('to'),fitz.Point):
        result['to']=fitz.Point(result['to'].x+target_offset,result['to'].y)
    return result


def locate_image(original,translated,box):
    """An image button retains its link only when its image can be identified."""
    for source in original.get_image_info(hashes=True):
        area=fitz.Rect(source['bbox'])
        if (area & box).get_area()<box.get_area()*.5:continue
        matches={tuple(image['bbox']) for image in translated.get_image_info(hashes=True) if image['digest']==source['digest']}
        if len(matches)==1:
            target=fitz.Rect(matches.pop());matrix=area.torect(target)
            return [box*matrix]
    return []


def locate_native_graphic(original,translated,box):
    """Keep vector-only buttons only when their visible pixels are unchanged."""
    if box.is_empty or not original.rect.contains(box) or not translated.rect.contains(box):return []
    a=original.get_pixmap(clip=box,matrix=fitz.Matrix(3,3),alpha=False)
    b=translated.get_pixmap(clip=box,matrix=fitz.Matrix(3,3),alpha=False)
    if a.width!=b.width or a.height!=b.height:return []
    source,target=a.samples,b.samples
    # Grafted vector paths can differ slightly at antialiased edges. Require
    # substantial nonwhite content and less than one intensity level of error.
    if sum(v<220 for v in source)<len(source)*.03:return []
    if sum(abs(x-y) for x,y in zip(source,target))<=len(source):return [box]
    return []

def rebuild_links(original,translated,protected,cancel=None):
    from .llm import check_cancel
    stats=defaultdict(int)
    for index in range(len(original)):
        check_cancel(cancel)
        page=translated[index]
        old_links=page.get_links();changed=bool(old_links)
        for old in old_links:page.delete_link(old)
        zones=[fitz.Rect(box) for i,box in protected if i==index]
        source_chars=visible_chars(original[index]);target_chars=visible_chars(page)
        source_cites=citations(source_chars);target_cites=citations(target_chars)
        for link in original[index].get_links():
            box=fitz.Rect(link['from'])
            kept=any((z & box).get_area()>=box.get_area()*.5 for z in zones)
            boxes=[box] if kept else locate(source_chars,target_chars,source_cites,target_cites,box)
            if not boxes:boxes=locate_image(original[index],page,box)
            if not boxes and not any(r is not None and (r&box).get_area()>=r.get_area()*.35 for _,r in source_chars):
                boxes=locate_native_graphic(original[index],page,box)
            if not boxes:stats['unmatched']+=1;continue
            for new_box in boxes:
                copied=copy_link(link,new_box,document=original)
                if copied:
                    page.insert_link(copied);changed=True
                    stats['preserved' if kept else 'relocated']+=1
        # Flush new annotation objects so get_links() sees them before dual export.
        if changed:translated.reload_page(page)
    return dict(stats)


