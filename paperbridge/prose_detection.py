"""Conservative English-prose detection, excluding math tokens and acronyms."""
import re
import unicodedata

CONNECTORS=set('the is are was were be been being and or can could may will would this that these those where thus then from with which using by of in as to for we our it its at on into than when hence therefore however'.split())
STARTERS=set('where thus then therefore however assuming given with for the this these our we it'.split())
MATH_FUNCTIONS=set('sin cos tan cot arcsin arccos arctan sinh cosh tanh log ln exp max min lim det diag tr rank'.split())


def is_symbolic_equation(text):
    """A relation containing operators and only functions / short variables."""
    text=unicodedata.normalize('NFKC',text or '')
    if re.search('[\u4e00-\u9fff]',text):return False
    if not re.search('[=<>≤≥⩽⩾≈∈]',text) or not re.search(r'[+\-−*/·⋅×∥√∫∂]',text):return False
    words=re.findall('[A-Za-z]+',text)
    if any(w.lower() in CONNECTORS for w in words):return False
    return bool(words) and all(w in MATH_FUNCTIONS or re.fullmatch(r'[A-Za-z]|[A-Z][a-z]{1,3}|[A-Z]{2,4}',w) for w in words)


def is_formula_annotation(text):
    """Recognize short native case labels together with their math condition."""
    text=unicodedata.normalize('NFKC',text or '')
    if re.search('[\u4e00-\u9fff]',text) or not re.search('[=<>≤≥⩽⩾∥]',text):return False
    words=re.findall('[A-Za-z]+',text)
    labels={'for','with','thumb','index','and','middle','finger','ring','little','otherwise','if'}
    return (any(w.lower() in ('for','with','if','otherwise') for w in words) and
            all(len(w)==1 or w.isupper() or w.lower() in labels for w in words))


def is_author_list(text):
    """A comma-separated byline with affiliation letters is preserved verbatim."""
    if re.search('[\u4e00-\u9fff]',text):return False
    if re.search('[·•]',text):
        names=[p.strip() for p in re.split('[·•]',text)]
        if len(names)>=3 and sum(bool(re.search('[0-9∗*†‡]',p)) for p in names)>=2:
            cleaned=[re.sub('[0-9∗*†‡]',' ',p).strip(' ,') for p in names]
            if all(2<=len(p.split())<=5 and all(re.fullmatch("[A-Z][A-Za-z’'.-]*",w) for w in p.split()) for p in cleaned):return True
    parts=[p.strip() for p in re.split('[,;]',text) if re.search('[A-Za-z]',p)]
    if len(parts)<3:return False
    marked=0
    for part in parts:
        part=re.sub('[∗*†‡0-9]',' ',part).strip()
        words=part.split()
        if words and re.fullmatch('[a-z]',words[-1]):words.pop();marked+=1
        if not 2<=len(words)<=4:return False
        if any(not re.fullmatch("[A-Z][A-Za-z’'.-]*",word) for word in words):return False
    return marked>=3


def has_english_prose(text):
    text=re.sub(r'\{\s*v\s*\d+\s*\}|<[^>]+>|\(cid:\d+\)',' ',text or '')
    text=re.sub(r'[\x00-\x1f]',' ',text)
    text=re.sub(r'https?://\S+|www\.\S+|[\w.+-]+@[\w.-]+\.[A-Za-z]{2,}',' ',text)
    if is_symbolic_equation(text):return False
    if is_author_list(text):return False
    words=re.findall(r'[A-Za-z]{2,}',text)
    lower=[w.lower() for w in words]
    count=sum(w in CONNECTORS for w in lower)
    chinese=bool(re.search('[\u4e00-\u9fff]',text))
    if chinese and re.match(r'^\s*(?:be|is|are|was|were)\s*[\u4e00-\u9fff]',text):return True
    if len(words)>=4 and count>=2:return True
    if not chinese and len(words)>=8 and sum(not w.isupper() for w in words)>=6:return True
    # Native subscripts and retained model/author names may add up to many
    # Latin words across a Chinese paragraph. Require a contiguous phrase,
    # rather than counting disconnected symbols as an untranslated sentence.
    if chinese:
        for match in re.finditer(r'[A-Za-z]{2,}(?:[ \t]+[A-Za-z]{2,}){7,}',text):
            if sum(not w.isupper() for w in match.group().split())>=6:return True
    if len(words)>=2 and lower[0] in STARTERS and count:return True
    if len(words)>=3 and count>=2:return True
    if len(words)==2 and count==2:return True
    return not chinese and len(words)==1 and lower[0] in ('where','with','given','assuming','hence','then','thus','however','therefore','abstract','introduction','conclusions','discussion')
