"""Read slide numbers independently of font rules. No changes to the presentation."""
from __future__ import annotations

from collections import Counter
import re
import unicodedata
from zipfile import BadZipFile

from lxml import etree as ET

from .engine import NS, Presentation, q

OFF = {"0", "false", "off"}
ON = {"1", "true", "on"}
# Only accept an isolated number or an explicit page label. Never search body prose for digits.
NUMBER = re.compile(
    r"(?P<prefix>page|slide|p\.?|第)?[:.]?[\-–—·(\[]?(?P<num>[0-9]{1,6})"
    r"(?:页|頁)?(?:(?:/|of|共)(?P<total>[0-9]{1,6})(?:页|頁)?)?[\-–—·)\]]?", re.I)
LABEL = re.compile(r"页码|頁碼|幻灯片编号|slide\s*(?:number|no\.)|page\s*(?:number|no\.)|ページ番号|슬라이드 번호", re.I)


def integer(node, attr, default=0):
    try:
        return int(node.get(attr, str(default))) if node is not None else default
    except ValueError:
        return default


def bounds(shape, width, height):
    """Find centre and extents, mapping nested group coordinates to the slide."""
    transform = shape.find("p:spPr/a:xfrm", NS)
    if transform is None or width <= 0 or height <= 0:
        return None
    off, ext = transform.find(q("a:off")), transform.find(q("a:ext"))
    if off is None or ext is None:
        return None
    x, y = integer(off, "x"), integer(off, "y")
    w, h = integer(ext, "cx"), integer(ext, "cy")
    for group in shape.iterancestors(q("p:grpSp")):
        tr = group.find("p:grpSpPr/a:xfrm", NS)
        if tr is None:
            continue
        origin, size = tr.find(q("a:chOff")), tr.find(q("a:chExt"))
        out, extent = tr.find(q("a:off")), tr.find(q("a:ext"))
        sx = integer(extent, "cx") / (integer(size, "cx") or 1)
        sy = integer(extent, "cy") / (integer(size, "cy") or 1)
        x, y = integer(out, "x") + (x-integer(origin,"x"))*sx, integer(out, "y") + (y-integer(origin,"y"))*sy
        w, h = w*sx, h*sy
    return (x+w/2)/width, (y+h/2)/height, w/width, h/height


def visible_shapes(root):
    if root is None:
        return
    for shape in root.findall("p:cSld/p:spTree//p:sp", NS):
        props = shape.find("p:nvSpPr/p:cNvPr", NS)
        if props is not None and props.get("hidden") in ON:
            continue
        if any(group.find("p:nvGrpSpPr/p:cNvPr[@hidden]", NS) is not None and
               group.find("p:nvGrpSpPr/p:cNvPr", NS).get("hidden") in ON
               for group in shape.iterancestors(q("p:grpSp"))):
            continue
        yield shape, props.get("name", "") if props is not None else ""


def inspect_slide(roots, size, expected):
    slide, layout, master = roots
    sources = [(slide, "本页")]
    if slide.get("showMasterSp") not in OFF:
        sources.append((layout, "版式"))
        if layout is None or layout.get("showMasterSp") not in OFF:
            sources.append((master, "母版"))
    candidates = []
    missing = "未找到自动页码或可识别的手动页码"
    for root, source in sources:
        for shape, name in visible_shapes(root):
            ph = shape.find("p:nvSpPr/p:nvPr/p:ph", NS)
            # Layout/master placeholders are templates, often present even in unnumbered decks.
            if ph is not None and root is not slide:
                continue
            is_number = ph is not None and ph.get("type") == "sldNum"
            body = shape.find(q("p:txBody"))
            if body is None:
                continue
            field = any(f.get("type", "").lower() == "slidenum" for f in body.iter(q("a:fld")))
            box = bounds(shape, *size)
            edge = ph is not None and ph.get("type") == "ftr"
            if box:
                x, y, w, h = box
                if x+w/2 <= 0 or y+h/2 <= 0 or x-w/2 >= 1 or y-h/2 >= 1:
                    continue
                edge = y >= .86 or (y <= .13 and (x < .2 or x > .8))
            if field:
                return {"status":"present", "value":str(expected), "source":source+"自动页码",
                        "detail":"按文稿起始编号和幻灯片顺序计算"}
            if ph is not None and ph.get("type") not in {"sldNum", "ftr"}:
                continue
            text = "".join(t.text or "" for t in body.iter(q("a:t"))).strip()
            compact = "".join(unicodedata.normalize("NFKC", text).split())
            match = NUMBER.fullmatch(compact)
            if not match:
                if is_number:
                    missing = "页码占位符为空或未填入可识别的编号"
                continue
            named = is_number or LABEL.search(name)
            explicit = match["prefix"] or "页" in compact or "頁" in compact
            if not (named or explicit or edge):
                continue
            number = int(match["num"])
            if not (named or explicit or match["total"]) and number > 999 and number != expected:
                continue
            ok = number == expected
            if root is not slide:
                ok = False
                detail = "模板中为固定数字，请核对实际页码"
            elif number != expected:
                detail = f"识别到数字 {number}，按文稿顺序应为 {expected}，请核对"
            else:
                detail = "编号与文稿顺序一致" if named or explicit else "页面边缘的数字与文稿顺序一致"
            candidates.append((bool(named or explicit), bool(ok), {
                "status":"present" if ok else "review", "value":text,
                "source":source+("手动页码" if named or explicit else "边缘数字"), "detail":detail}))
    if candidates:
        return max(candidates, key=lambda item: item[:2])[2]
    return {"status":"missing", "value":"", "source":"", "detail":missing}


def page_report(deck):
    presentation = deck.xml("ppt/presentation.xml")
    start = integer(presentation, "firstSlideNum", 1)
    size = presentation.find(q("p:sldSz"))
    dimensions = (integer(size, "cx"), integer(size, "cy"))
    rows = []
    for slide, parts in zip(deck.slides, deck.parts):
        expected = start + slide["number"] - 1
        try:
            result = inspect_slide(tuple(deck.xml(part) for part in parts), dimensions, expected)
        except (BadZipFile, ET.XMLSyntaxError, ValueError, ArithmeticError):
            result = {"status":"review", "value":"", "source":"", "detail":"无法完整读取本页或模板"}
        rows.append({**slide, "expected":expected, **result})
    counts = Counter(item["status"] for item in rows)
    return {"slides":len(rows), "start":start, "present":counts["present"],
            "missing":counts["missing"], "review":counts["review"], "items":rows}


def inspect_bytes(data):
    return page_report(Presentation(data))
