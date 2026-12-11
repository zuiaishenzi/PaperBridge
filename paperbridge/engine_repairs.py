"""Narrow BabelDOC hooks for clipped text layers and paragraph failures."""
import re
import copy
import unicodedata
import statistics
from collections import defaultdict
from difflib import SequenceMatcher

def compact(text):
    return re.sub(r'\W+', '',unicodedata.normalize('NFKC',text or '')).lower()

def translate_around_formulas(text,translate):
    """Translate a whole sentence while retaining opaque formula placeholders."""
    from .rich_contract import validate_text
    output=translate(text)
    validate_text(text,output)
    return output

def paragraph_chars(para):
    for comp in para.pdf_paragraph_composition:
        if comp.pdf_line:yield from comp.pdf_line.pdf_character
        elif comp.pdf_formula:yield from comp.pdf_formula.pdf_character
        elif comp.pdf_character:yield comp.pdf_character

def visible_score(para,page,lookup):
    total=matched=0
    for char in paragraph_chars(para):
        text=char.char_unicode or ''
        if len(text)!=1 or not text.isascii() or not text.isalpha():continue
        total+=1;b=char.box
        x,y=b.x,page.rect.height-(b.y+b.y2)/2
        if any(abs(r.x0-x)<1.25 and r.y0-1<=y<=r.y1+1 for r in lookup[text]):matched+=1
    return matched/max(total,1)


def remove_duplicate_paragraphs(document,pdf):
    removed=0
    for page in document.page:
        original=pdf[page.page_number];lookup=defaultdict(list)
        import pymupdf as fitz
        for block in original.get_text('rawdict',flags=fitz.TEXTFLAGS_RAWDICT & ~fitz.TEXT_PRESERVE_IMAGES)['blocks']:
            for line in block.get('lines',[]):
                for span in line['spans']:
                    for char in span['chars']:lookup[char['c']].append(fitz.Rect(char['bbox']))
        kept=[];texts=[];scores=[]
        for para in page.pdf_paragraph:
            text=compact(para.unicode);box=para.box
            if len(text)<60 or box is None:
                kept.append(para);texts.append(text);scores.append(None);continue
            duplicate=None
            for i,previous in enumerate(kept):
                b=previous.box
                if b is None or len(texts[i])<60:continue
                intersection=max(0,min(box.x2,b.x2)-max(box.x,b.x))*max(0,min(box.y2,b.y2)-max(box.y,b.y))
                union=(box.x2-box.x)*(box.y2-box.y)+(b.x2-b.x)*(b.y2-b.y)-intersection
                if intersection/max(union,1)>.65 and SequenceMatcher(None,text,texts[i],autojunk=False).ratio()>.94:
                    duplicate=i;break
            if duplicate is None:
                kept.append(para);texts.append(text);scores.append(None)
            else:
                i=duplicate
                if scores[i] is None:scores[i]=visible_score(kept[i],original,lookup)
                score=visible_score(para,original,lookup)
                if score>scores[i]:kept[i]=para;texts[i]=text;scores[i]=score
                removed+=1
        page.pdf_paragraph=kept
    return removed

def install_repairs(source,context=None,scan_layout=None):
    import pymupdf as fitz
    from babeldoc.format.pdf.document_il.midend.paragraph_finder import ParagraphFinder
    from babeldoc.format.pdf.document_il.midend.il_translator import ILTranslator
    from babeldoc.format.pdf.document_il.midend.il_translator_llm_only import ILTranslatorLLMOnly
    from babeldoc.format.pdf.document_il.utils.layout_helper import get_paragraph_unicode
    from babeldoc.format.pdf.document_il.midend.typesetting import Typesetting
    from babeldoc.format.pdf.document_il.midend.styles_and_formulas import StylesAndFormulas
    from .inline_formulas import compact_inline_formulas,clone_geometry,normalize_chinese_spacing,normalize_scanned_body_sizes
    from .prose_detection import has_english_prose
    from .paragraph_repair import rejoin_fragmented_lines,protect_url_line,rejoin_scanned_paragraphs
    from .inline_math import protect_inline_definitions
    from .native_vectors import capture_vectors,restore_vectors
    state={'duplicate_paragraphs_removed':0,'recovered_paragraphs':0,'fallback_bypasses':0,'untranslated_paragraphs':[],
           'background_characters_reordered':0,'inline_formulas_compacted':0,'rejoined_prose_lines':0,'inline_definitions_protected':0,'chinese_spaces_removed':0,'stacked_vectors_protected':0,'native_url_lines_protected':0}
    from .paragraph_memory import ParagraphMemory
    memory=ParagraphMemory(source,context);state['paragraphs']=memory.records
    source_periods={};scan_body_sizes={}
    snapshots={};attempted=set();failures={}
    from .background_order import install_background_repair
    install_background_repair(source,state)
    original_process=ParagraphFinder.process
    def process(self,document):
        result=original_process(self,document)
        with fitz.open(source) as pdf:
            state['duplicate_paragraphs_removed']+=remove_duplicate_paragraphs(document,pdf)
            for page in document.page:
                if scan_layout and page.page_number in scan_layout:
                    state['rejoined_prose_lines']+=rejoin_scanned_paragraphs(page,pdf[page.page_number],self,scan_layout[page.page_number])
                state['rejoined_prose_lines']+=rejoin_fragmented_lines(page,pdf[page.page_number],self)
        for page in document.page:
            if scan_layout and page.page_number in scan_layout:
                sizes=[c.pdf_style.font_size for p in page.pdf_paragraph if p.layout_label in ('plain text','text','paragraph')
                       for c in paragraph_chars(p) if c.pdf_style and 4<=c.pdf_style.font_size<=20 and re.search('[A-Za-z]',c.char_unicode or '')]
                if len(sizes)>=20:
                    reference=statistics.median(sizes)
                    for p in page.pdf_paragraph:scan_body_sizes[id(p)]=reference
            for para in page.pdf_paragraph:
                source_periods[id(para)]=[clone_geometry(c) for c in paragraph_chars(para) if c.char_unicode=='.']
                if para.layout_label in ('plain text','text','paragraph'):para.first_line_indent=True
        return result
    ParagraphFinder.process=process
    original_styles=StylesAndFormulas.process
    def styles(self,document):
        vectors={id(p):capture_vectors(p) for page in document.page for p in page.pdf_paragraph}
        result=original_styles(self,document)
        for page in document.page:
            for paragraph in page.pdf_paragraph:
                state['native_url_lines_protected']+=protect_url_line(paragraph,self)
                state['stacked_vectors_protected']+=restore_vectors(paragraph,vectors.get(id(paragraph)),self)
                state['inline_definitions_protected']+=protect_inline_definitions(paragraph,self)
        return result
    StylesAndFormulas.process=styles
    original_create=Typesetting.create_typesetting_units
    def create(self,paragraph,fonts):
        if id(paragraph) in scan_body_sizes:normalize_scanned_body_sizes(paragraph,scan_body_sizes[id(paragraph)])
        if context and context.get('layout_ids') and memory.by_object.get(id(paragraph),{}).get('id') in context['layout_ids']:
            for comp in paragraph.pdf_paragraph_composition:
                run=comp.pdf_same_style_unicode_characters
                if run and run.pdf_style and re.search('[\u4e00-\u9fff]',run.unicode or ''):
                    run.pdf_style=copy.copy(run.pdf_style);run.pdf_style.font_size*=.96
        state['chinese_spaces_removed']+=normalize_chinese_spacing(paragraph)
        state['inline_formulas_compacted']+=compact_inline_formulas(paragraph,source_periods.get(id(paragraph),()))
        return original_create(self,paragraph,fonts)
    Typesetting.create_typesetting_units=create
    original_post=ILTranslator.post_translate_paragraph
    def post(self,paragraph,tracker,translate_input,translated_text):
        result=original_post(self,paragraph,tracker,translate_input,translated_text)
        memory.remember(paragraph,translate_input,translated_text)
        return result
    ILTranslator.post_translate_paragraph=post
    original_translate=ILTranslator.translate_paragraph
    def translate(self,paragraph,page,*args,**kwargs):
        snapshot=snapshots.get(id(paragraph)) or copy.copy(paragraph)
        before=get_paragraph_unicode(snapshot)
        body=has_english_prose(before)
        direct=body and getattr(self,'use_as_fallback',False)
        if direct:
            paragraph.unicode=before
            state['fallback_bypasses']+=1
            result=None
        else:result=original_translate(self,paragraph,page,*args,**kwargs)
        after=get_paragraph_unicode(paragraph)
        if body and (not re.search('[\u4e00-\u9fff]',after) or has_english_prose(after)):
            # Restore the complete source, including any words lost by a partial
            # rich-text response. Retain native formula objects as placeholders.
            from babeldoc.format.pdf.document_il.midend.il_translator import ParagraphTranslateTracker
            attempted.add(id(paragraph))
            for attempt in range(2):
                try:
                    self.translation_config.raise_if_cancelled()
                    paragraph.unicode=snapshot.unicode
                    paragraph.pdf_paragraph_composition=list(snapshot.pdf_paragraph_composition)
                    plain=self.get_translate_input(paragraph,disable_rich_text_translate=True)
                    if plain is None:raise ValueError('正文无法重建翻译输入。')
                    translated=translate_around_formulas(plain.unicode,self.translate_engine.translate)
                    tracker=ParagraphTranslateTracker()
                    self.post_translate_paragraph(paragraph,tracker,plain,translated)
                    actual=get_paragraph_unicode(paragraph)
                    if not re.search('[\u4e00-\u9fff]',actual) or has_english_prose(actual):raise ValueError('补译后仍有英文正文。')
                    state['recovered_paragraphs']+=1
                    failures.pop(id(paragraph),None)
                    break
                except Exception as exc:
                    self.translation_config.raise_if_cancelled()
                    if attempt==0 and isinstance(exc,(ValueError,TypeError,KeyError)):continue
                    paragraph.unicode=snapshot.unicode
                    paragraph.pdf_paragraph_composition=list(snapshot.pdf_paragraph_composition)
                    failures[id(paragraph)]=memory.warning(paragraph,'整句补译后仍不完整，已保留原文，请检查。',type(exc).__name__+': '+str(exc)[:180])
                    break
            if direct:
                pbar=args[0] if args else kwargs.get('pbar')
                if pbar is not None:pbar.advance(1)
        return result
    ILTranslator.translate_paragraph=translate
    original_document=ILTranslatorLLMOnly.translate
    def document_translate(self,document):
        for page in document.page:
            for paragraph in page.pdf_paragraph:
                snapshot=copy.copy(paragraph)
                snapshot.pdf_paragraph_composition=list(paragraph.pdf_paragraph_composition)
                snapshots[id(paragraph)]=snapshot
                memory.register(paragraph,page,self.il_translator)
        if context and not context.get('legacy'):
            from babeldoc.format.pdf.document_il.midend.il_translator import ParagraphTranslateTracker
            for page in document.page:
                for paragraph in page.pdf_paragraph:
                    record=memory.by_object.get(id(paragraph))
                    if not record:continue
                    if record['id'] not in memory.selected:
                        if not memory.replay(paragraph,self.il_translator) and has_english_prose(record['source_text']):
                            failures[id(paragraph)]=memory.warning(paragraph,'该段落尚无完整译文，请单独补译。')
                        continue
                    plain=memory.inputs[id(paragraph)]
                    for attempt in range(2):
                        try:
                            snapshot=snapshots[id(paragraph)]
                            paragraph.unicode=snapshot.unicode
                            paragraph.pdf_paragraph_composition=list(snapshot.pdf_paragraph_composition)
                            translated=translate_around_formulas(plain.unicode,self.il_translator.translate_engine.translate)
                            self.il_translator.post_translate_paragraph(paragraph,ParagraphTranslateTracker(),plain,translated)
                            state['recovered_paragraphs']+=1
                            break
                        except Exception as exc:
                            self.il_translator.translation_config.raise_if_cancelled()
                            if attempt==0 and isinstance(exc,(ValueError,TypeError,KeyError)):continue
                            paragraph.unicode=snapshots[id(paragraph)].unicode
                            paragraph.pdf_paragraph_composition=list(snapshots[id(paragraph)].pdf_paragraph_composition)
                            failures[id(paragraph)]=memory.warning(paragraph,'所选段落补译失败，保留原文。',str(exc)[:180])
                            break
            if memory.selected-memory.seen:raise ValueError('所选段落未在原文中找到，已停止修复。')
            state['untranslated_paragraphs']=list(failures.values())
            return
        if context and context.get('legacy'):
            if len(memory.seen)!=len(context.get('excerpts',[])):raise ValueError('旧报告问题段落未能唯一匹配，未发送正文。')
            self.il_translator.translate_engine.repair_allowed=memory.allowed_inputs
        result=original_document(self,document)
        for page in document.page:
            for paragraph in page.pdf_paragraph:
                snapshot=snapshots.get(id(paragraph),paragraph)
                expected_prose=has_english_prose(get_paragraph_unicode(snapshot))
                def incomplete(text):
                    return has_english_prose(text) or (expected_prose and not re.search('[\u4e00-\u9fff]',text))
                remaining=get_paragraph_unicode(paragraph)
                if incomplete(remaining) and id(paragraph) not in attempted:
                    self.il_translator.translate_paragraph(paragraph,page)
                if not incomplete(get_paragraph_unicode(paragraph)):
                    failures.pop(id(paragraph),None)
                else:
                    failures.setdefault(id(paragraph),memory.warning(paragraph,'正文未完整恢复或补译，请检查。'))
        state['untranslated_paragraphs']=list(failures.values())
        return result
    ILTranslatorLLMOnly.translate=document_translate
    return state
