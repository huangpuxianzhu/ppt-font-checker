"""Read font inheritance and patch only selected DrawingML text runs.

Original ZIP members are preserved byte-for-byte unless a slide is changed.
Unknown inheritance is reported, never silently counted as compliant.
"""
from __future__ import annotations

from collections import Counter, defaultdict
from copy import copy, deepcopy
from shutil import copyfileobj
from dataclasses import dataclass
from io import BytesIO
import posixpath
import re
import unicodedata
from zipfile import ZipFile, BadZipFile

from lxml import etree as ET

from .constants import MAX_FILE_BYTES, FILE_TOO_LARGE

NS = {
    "a": "http://schemas.openxmlformats.org/drawingml/2006/main",
    "p": "http://schemas.openxmlformats.org/presentationml/2006/main",
    "r": "http://schemas.openxmlformats.org/officeDocument/2006/relationships",
}
LANGUAGES = {"zh": "中文", "ja": "日文", "ko": "韩文", "en": "英文"}
LANG_TAGS = {"zh": "zh-CN", "ja": "ja-JP", "ko": "ko-KR", "en": "en-US"}
MAX_UNPACKED_BYTES = 500 * 1024 * 1024
ALIASES = {"微软雅黑": "microsoft yahei", "宋体": "simsun", "黑体": "simhei", "メイリオ": "meiryo"}


def _safe_int(node, attr, default=0):
    try:
        return int(node.get(attr, str(default))) if node is not None else default
    except ValueError:
        return default


def _run_offsets(segments):
    offsets = {}
    seen = set()
    for seg in segments:
        para = seg.paragraph
        if para in seen:
            continue
        seen.add(para)
        pos = 0
        for node in para:
            if node.tag in {q("a:r"), q("a:fld")}:
                offsets[node] = pos
                pos += len(node.findtext("a:t", default="", namespaces=NS))
    return offsets


def q(name):
    prefix, local = name.split(":")
    return "{" + NS[prefix] + "}" + local


def font_key(value):
    value = " ".join((value or "").casefold().split())
    return ALIASES.get(value, value)


def validate_font_name(name):
    if not isinstance(name, str) or not name.strip() or len(name) > 100:
        raise ValueError("字体名称不能为空，且不能超过 100 个字符。")
    if any(ord(c) < 32 or 0xD800 <= ord(c) <= 0xDFFF or c in "\ufffe\uffff" for c in name) or name.strip().startswith("+"):
        raise ValueError("请输入具体的字体名称，不支持主题引用或控制字符。")
    return name.strip()


def validate_rules(rules):
    if not isinstance(rules, dict) or set(rules) != set(LANGUAGES):
        raise ValueError("请分别填写中、日、韩、英四种标准字体。")
    return {lang: validate_font_name(name) for lang, name in rules.items()}


SYMBOL_FONTS = {"symbol", "wingdings", "wingdings 2", "wingdings 3", "webdings"}
NUMBER_SCRIPTS = {"number", "number_ea"}
SYMBOL_SCRIPTS = {"symbol", "symbol_ea"}
FOLLOW_SCRIPTS = NUMBER_SCRIPTS | SYMBOL_SCRIPTS
TEXT_SCRIPTS = {"han", "ja", "ko", "en"}
EAST_SCRIPTS = {"han", "ja", "ko", "number_ea", "symbol_ea"}
# Ordinary separators, arithmetic, currency and units. Do not broadly include
# Unicode So (icons, emoji) or private-use characters.
COMMON_SIGNS = frozenset("|｜¦~～+＋−=＝<>＜＞±×÷≠≈≤≥∞∑√^$＄¥￥€£₩￦¢₹°℃℉→←↑↓↔⇒⇔∕∣│")


def script_of(char):
    n = ord(char)
    category = unicodedata.category(char)
    if char.isspace():
        return "neutral"
    if char in COMMON_SIGNS or (category.startswith("P") and
                                (n < 0x300 or 0x2000 <= n <= 0x206F or
                                 0x3000 <= n <= 0x303F or 0xFE10 <= n <= 0xFE6F or
                                 0xFF01 <= n <= 0xFF65 or char == "・")):
        return "symbol_ea" if unicodedata.east_asian_width(char) in {"W", "F"} else "symbol"
    if 0x3400 <= n <= 0x9FFF or 0xF900 <= n <= 0xFAFF or 0x20000 <= n <= 0x323AF:
        return "han"
    if 0x3040 <= n <= 0x30FF or 0x31F0 <= n <= 0x31FF or 0xFF66 <= n <= 0xFF9F:
        return "ja"
    if 0xAC00 <= n <= 0xD7AF or 0x1100 <= n <= 0x11FF or 0x3130 <= n <= 0x318F:
        return "ko"
    if "0" <= char <= "9":
        return "number"
    if 0xFF10 <= n <= 0xFF19:
        return "number_ea"
    if "LATIN" in unicodedata.name(char, ""):
        return "en"
    return "unknown"


def language_tag(value):
    prefix = (value or "").lower().split("-")[0]
    return prefix if prefix in LANGUAGES else None


def language_tags(chain):
    """Read the closest language declarations, without hiding a run's altLang behind a master default."""
    tag = None
    for node, _ in chain:
        tag = tag or node.get("lang")
        alternate = node.get("altLang")
        if language_tag(tag) in {"zh", "ja", "ko"} or language_tag(alternate) in {"zh", "ja", "ko"}:
            return tag, alternate
    return tag, None


def dominant(counts, primary):
    maximum = max(counts.values(), default=0)
    if not maximum:
        return None
    tied = [lang for lang, count in counts.items() if count == maximum]
    return primary if primary in tied else tied[0]


def body_language(text, tag, primary):
    """Count only actual letters, never separators, signs or numbers."""
    scripts = Counter(script_of(char) for char in text)
    hints = {key for key in ("ja", "ko") if scripts[key]}
    han = language_tag(tag)
    if han not in {"zh", "ja", "ko"}:
        han = next(iter(hints)) if len(hints) == 1 else primary
    counts = Counter({lang: scripts[lang] for lang in ("en", "ja", "ko")})
    counts[han] += scripts["han"]
    return dominant(counts, primary)


def split_text(text, context, tag, primary, body_context="", shape_context="", *, alt_tag=None):
    scripts = [script_of(c) for c in text]
    context_scripts = {script_of(c) for c in context}
    east_tag = language_tag(tag)
    run_hints = set(scripts) & {"ja", "ko"}
    hints = context_scripts & {"ja", "ko"}
    body_hints = {script_of(c) for c in body_context} & {"ja", "ko"}
    if len(run_hints) == 1:
        han_language = next(iter(run_hints))
        source = "同段文字"
    elif len(hints) == 1 and (hints == {"ja"} or (primary in {"ja", "ko"} and hints == {primary})):
        han_language = next(iter(hints))
        source = "同段文字"
    elif east_tag in {"zh", "ja", "ko"} and primary in {"ja", "ko"} and east_tag != primary and body_hints == {primary}:
        han_language = primary
        source = "同文本框文字"
    elif east_tag in {"zh", "ja", "ko"}:
        han_language = east_tag
        source = "文档语言标记"
    elif len(hints) == 1:
        han_language = next(iter(hints))
        source = "同段文字"
    elif not hints and language_tag(alt_tag) in {"zh", "ja", "ko"}:
        han_language = language_tag(alt_tag)
        source = "备用语言标记（" + alt_tag + "）"
    elif not hints and primary in {"zh", "ja", "ko"} and context_scripts & FOLLOW_SCRIPTS:
        han_language = primary
        source = "混排汉字参考文档主要语言"
    else:
        han_language = None
        source = ""
    follow_language = primary
    follow_source = "文档主要语言"
    for scope, label in ((context, "同段主体"), (body_context, "所在文本框或单元格主体"),
                         (shape_context, "所在表格主体")):
        language = body_language(scope, han_language or tag, primary)
        if language:
            follow_language, follow_source = language, label
            break

    # Spaces do not determine the language or create their own findings.
    previous = next((kind for kind in scripts if kind != "neutral"), "unknown")
    for i, kind in enumerate(scripts):
        if kind == "neutral":
            scripts[i] = previous
        else:
            previous = kind
    # Group +18.5% and similar sequences when they use the same OOXML font slot.
    # Never cross a text run or combine full-width and Western font slots.
    pieces = []
    start = 0
    while start < len(text):
        script = scripts[start]
        end = start + 1
        if script in FOLLOW_SCRIPTS:
            while (end < len(text) and scripts[end] in FOLLOW_SCRIPTS
                   and (script in EAST_SCRIPTS) == (scripts[end] in EAST_SCRIPTS)):
                end += 1
            if any(s in NUMBER_SCRIPTS for s in scripts[start:end]):
                script = "number_ea" if script in EAST_SCRIPTS else "number"
        else:
            while end < len(text) and scripts[end] == script:
                end += 1
        language = han_language if script == "han" else (script if script in LANGUAGES else None)
        language_source = source if script == "han" else "字符类型"
        if script in FOLLOW_SCRIPTS:
            language = follow_language
            language_source = ("数字跟随" if script in NUMBER_SCRIPTS else "符号跟随") + follow_source
        pieces.append({"start": start, "end": end, "text": text[start:end], "script": script,
                       "language": language, "suggested_language": primary if script == "han" and not language else None,
                       "language_source": language_source})
        start = end

    merged = []
    for part in pieces:
        # Keep sentence punctuation with its text when the font slot agrees.
        # Leave independent separators and mixed-script numbers addressable.
        if merged and part["language"] and part["language"] == merged[-1]["language"]:
            left, right = merged[-1]["script"], part["script"]
            same_slot = (left in EAST_SCRIPTS) == (right in EAST_SCRIPTS)
            both_text = left in TEXT_SCRIPTS and right in TEXT_SCRIPTS
            single_family = not ({"han", "ja", "ko"} & context_scripts and "en" in context_scripts)
            trailing_mark = right == "symbol_ea" and part["text"].strip() in {"。","，","、","！","？","：","；"}
            join_follower = ((single_family or trailing_mark) and (left in TEXT_SCRIPTS or right in TEXT_SCRIPTS)
                             and "number_ea" not in {left, right})
            if same_slot and (both_text or join_follower):
                if right in TEXT_SCRIPTS and left not in TEXT_SCRIPTS:
                    merged[-1]["script"] = right
                    merged[-1]["language_source"] = part["language_source"]
                merged[-1]["text"] += part["text"]
                merged[-1]["end"] = part["end"]
                continue
        merged.append(part)
    return merged


@dataclass
class Segment:
    id: str
    part: str
    node: object
    paragraph: object
    shape: object
    chain: list
    theme: object
    text: str
    start: int
    end: int
    script: str
    language: str | None
    suggested_language: str | None
    language_source: str
    slide: int
    object_name: str
    location: str
    context: str
    editable: bool = True
    theme_uncertain: bool = False

    @property
    def font_slot(self):
        if self.script == "unknown":
            return None
        return "ea" if self.script in EAST_SCRIPTS else "latin"


class Presentation:
    def __init__(self, data: bytes, primary="zh", *, _verify_export=False):
        if primary not in {"zh", "ja", "ko", "en"}:
            raise ValueError("无效的文档主要语言。")
        if not _verify_export and len(data) > MAX_FILE_BYTES:
            raise ValueError(FILE_TOO_LARGE)
        self.data, self.primary = data, primary
        try:
            self.zip = ZipFile(BytesIO(data))
            infos = self.zip.infolist()
            if len(infos) > 20000:
                raise ValueError("PPTX 内部文件数量超过 20000 个。")
            if sum(i.file_size for i in infos) > MAX_UNPACKED_BYTES:
                raise ValueError("PPTX 解压后超过 500 MB，请压缩媒体或拆分文件。")
            if len({i.filename for i in infos}) != len(infos):
                raise ValueError("PPTX 包含重复条目，无法可靠修改。")
            if any(i.flag_bits & 1 for i in infos):
                raise ValueError("不支持加密的 PPTX。")
            self.names = set(self.zip.namelist())
            if "ppt/presentation.xml" not in self.names:
                raise ValueError("这不是有效的 PPTX 文件；旧版 PPT 或加密文件不受支持。")
            self.trees = {}
            self.parts = []
            self.slides = []
            self._collect()
        except (BadZipFile, ET.XMLSyntaxError, KeyError, RuntimeError) as exc:
            raise ValueError("无法读取 PPTX，请确认文件完整且未加密。") from exc

    def xml(self, part):
        if not part or part not in self.names:
            return None
        if part not in self.trees:
            raw = self.zip.read(part)
            parser = ET.XMLParser(resolve_entities=False, no_network=True, load_dtd=False)
            root = ET.fromstring(raw, parser)
            if root.getroottree().docinfo.doctype:
                raise ValueError("不支持包含 DTD 的 XML。")
            self.trees[part] = root
        return self.trees[part]

    def rels(self, part):
        rel_part = posixpath.join(posixpath.dirname(part), "_rels", posixpath.basename(part) + ".rels")
        root = self.xml(rel_part)
        result = {}
        if root is not None:
            for node in root:
                if node.get("TargetMode") == "External":
                    continue
                target = node.get("Target", "")
                resolved = target.lstrip("/") if target.startswith("/") else posixpath.normpath(posixpath.join(posixpath.dirname(part), target))
                result[node.get("Id")] = (resolved, node.get("Type", "").rsplit("/", 1)[-1])
        return result

    def related(self, part, kind):
        return next((path for path, type_ in self.rels(part).values() if type_ == kind), None) if part else None

    def _collect(self):
        presentation = self.xml("ppt/presentation.xml")
        if presentation.tag != q("p:presentation"):
            raise ValueError("暂不支持 Strict OOXML 格式，请在 PowerPoint 中另存为普通 PPTX。")
        relationships = self.rels("ppt/presentation.xml")
        for index, sid in enumerate(presentation.findall("p:sldIdLst/p:sldId", NS), 1):
            rel = relationships.get(sid.get(q("r:id")))
            if not rel or rel[1] != "slide" or rel[0] not in self.names:
                raise ValueError("幻灯片关系损坏，无法继续。")
            part = rel[0]
            slide = self.xml(part)
            self.slides.append({"number": index, "hidden": slide.get("show") in {"0", "false", "off"}})
            layout_part = self.related(part, "slideLayout")
            master_part = self.related(layout_part, "slideMaster")
            if slide.find("p:cSld/p:spTree", NS) is None:
                raise ValueError("幻灯片结构缺失。")
            self.parts.append((part, layout_part, master_part))
        if not self.slides:
            raise ValueError("PPTX 中没有幻灯片。")


class Deck(Presentation):
    def warn(self, slide, name, reason):
        item = {"slide": slide, "object_name": name, "reason": reason}
        if item not in self.coverage:
            self.coverage.append(item)

    def _collect(self):
        super()._collect()
        self.segments = []
        self.coverage = []
        if any(name.startswith("_xmlsignatures/") for name in self.names):
            raise ValueError("暂不修改带数字签名的 PPTX，请先另存为未签名副本。")

        default_style = self.xml("ppt/presentation.xml").find("p:defaultTextStyle", NS)
        for index, (part, layout_part, master_part) in enumerate(self.parts, 1):
            slide = self.xml(part)
            theme_part = self.related(master_part, "theme")
            layout, master, theme = self.xml(layout_part), self.xml(master_part), self.xml(theme_part)
            uncertain = any(self.related(p, "themeOverride") for p in (part, layout_part, master_part) if p)
            if uncertain:
                self.warn(index, "主题", "包含主题覆盖；依赖主题的字体需人工确认")
            for inherited, label in ((layout, "版式"), (master, "母版")):
                if inherited is not None:
                    visible_shapes = inherited.xpath("./p:cSld/p:spTree//p:sp[p:txBody]", namespaces=NS)
                    if any(self._placeholder(s) is None and "".join(s.xpath(".//a:t/text()", namespaces=NS)).strip() for s in visible_shapes):
                        self.warn(index, label, "含独立文字，第一版仅检查其继承样式，不修改独立文字")
            tree = slide.find("p:cSld/p:spTree", NS)
            self._walk(tree, index, part, layout, master, theme, default_style, uncertain)

    @staticmethod
    def _placeholder(shape):
        return shape.find("p:nvSpPr/p:nvPr/p:ph", NS)

    def _matching_shape(self, source, root, by_type=False):
        ph = self._placeholder(source)
        if ph is None or root is None:
            return None
        target_type = ph.get("type", "obj")
        target_idx = ph.get("idx")
        candidates = root.findall("p:cSld/p:spTree/p:sp", NS)
        for candidate in candidates:
            other = self._placeholder(candidate)
            if other is None:
                continue
            if not by_type:
                if target_idx is not None:
                    if other.get("idx") == target_idx:
                        return candidate
                elif other.get("idx") is None and other.get("type", "obj") == target_type:
                    return candidate
            else:
                master_type = {"obj": "body", "subTitle": "body", "ctrTitle": "title"}.get(target_type, target_type)
                if other.get("type", "obj") == master_type:
                    return candidate
        if not by_type and target_idx in {None, "0"}:
            for candidate in candidates:
                other = self._placeholder(candidate)
                if other is not None and other.get("type", "obj") == target_type:
                    if target_idx is None or other.get("idx") is None:
                        return candidate
        return None

    @staticmethod
    def _style_nodes(style, level):
        if style is None:
            return []
        return [n for n in (style.find(f"a:lvl{level + 1}pPr/a:defRPr", NS), style.find("a:defPPr/a:defRPr", NS)) if n is not None]

    def _shape_nodes(self, shape, level, include_paragraph=False):
        if shape is None:
            return []
        result = []
        if include_paragraph:
            for p in shape.findall("p:txBody/a:p", NS):
                props = p.find("a:pPr", NS)
                if props is not None and _safe_int(props, "lvl") == level:
                    default = props.find("a:defRPr", NS)
                    if default is not None:
                        result.append((default, "占位符段落"))
                    break
        result.extend((n, "文本框列表样式") for n in self._style_nodes(shape.find("p:txBody/a:lstStyle", NS), level))
        font_ref = shape.find("p:style/a:fontRef", NS)
        if font_ref is not None:
            result.append((font_ref, "形状主题引用"))
        return result

    def _chain(self, run, paragraph, shape, layout, master, default_style, table):
        props = paragraph.find("a:pPr", NS)
        level = min(8, max(0, _safe_int(props, "lvl"))) if props is not None else 0
        result = [(run.find("a:rPr", NS), "文字直接设置"), (paragraph.find("a:pPr/a:defRPr", NS), "段落默认")]
        if table:
            # Table styles have conditional first/last row, column and banding precedence.
            # Do not pretend the slide's default text style resolves a table style.
            result.extend((n, "单元格列表样式") for n in self._style_nodes(paragraph.getparent().find("a:lstStyle", NS), level))
            return [(node, source) for node, source in result if node is not None]
        result.extend(self._shape_nodes(shape, level))
        layout_shape = self._matching_shape(shape, layout)
        result.extend(self._shape_nodes(layout_shape, level, True))
        ph_source = layout_shape if layout_shape is not None else shape
        master_shape = self._matching_shape(ph_source, master, True)
        result.extend(self._shape_nodes(master_shape, level, True))
        ph = self._placeholder(ph_source)
        kind = ph.get("type", "obj") if ph is not None else None
        style_type = "titleStyle" if kind in {"title", "ctrTitle"} else "bodyStyle" if kind in {"body", "obj", "subTitle"} else "otherStyle"
        if master is not None:
            result.extend((n, "母版文字样式") for n in self._style_nodes(master.find(f"p:txStyles/p:{style_type}", NS), level))
        result.extend((n, "演示文稿默认") for n in self._style_nodes(default_style, level))
        return [(node, source) for node, source in result if node is not None]

    def _walk(self, tree, index, part, layout, master, theme, default_style, uncertain, prefix=""):
        for shape_index, shape in enumerate(tree, 1):
            local = ET.QName(shape).localname
            if local in {"nvGrpSpPr", "grpSpPr", "extLst"}:
                if local == "extLst" and shape.xpath(".//a:t", namespaces=NS):
                    self.warn(index, "扩展内容", "扩展中的文字未覆盖")
                continue
            names = shape.xpath("./p:nvSpPr/p:cNvPr/@name | ./p:nvGraphicFramePr/p:cNvPr/@name | ./p:nvPicPr/p:cNvPr/@name | ./p:nvGrpSpPr/p:cNvPr/@name", namespaces=NS)
            name = prefix + (names[0] if names else f"对象 {shape_index}")
            if local == "grpSp":
                self._walk(shape, index, part, layout, master, theme, default_style, uncertain, name + " / ")
                continue
            if local == "pic":
                self.warn(index, name, "图片内容未识别文字")
                continue
            if local not in {"sp", "graphicFrame", "cxnSp"}:
                self.warn(index, name, "此类对象未覆盖")
                continue
            tables = shape.findall("a:graphic/a:graphicData/a:tbl", NS)
            if local == "graphicFrame" and not tables:
                self.warn(index, name, "图表、SmartArt 或嵌入对象未覆盖")
                continue
            bodies = [(shape.find("p:txBody", NS), "", False)]
            shape_context = "".join(shape.xpath(".//a:t/text()", namespaces=NS))
            for table in tables:
                for row_index, row in enumerate(table.findall("a:tr", NS), 1):
                    for col_index, cell in enumerate(row.findall("a:tc", NS), 1):
                        bodies.append((cell.find("a:txBody", NS), f"表格 R{row_index}C{col_index} · ", True))
            for body, location, is_table in bodies:
                if body is None:
                    continue
                body_context = "".join(body.xpath(".//a:t/text()", namespaces=NS))
                for p_index, paragraph in enumerate(body.findall("a:p", NS), 1):
                    context = "".join(paragraph.xpath("./a:r/a:t/text() | ./a:fld/a:t/text()", namespaces=NS))
                    if paragraph.xpath(".//a:buChar | .//a:buBlip | .//a:buAutoNum", namespaces=NS):
                        self.warn(index, name, "项目符号字体未覆盖")
                    if paragraph.xpath(".//*[local-name()='oMath' or local-name()='oMathPara']"):
                        self.warn(index, name, "公式文字未覆盖")
                    for run in paragraph:
                        if run.tag not in {q("a:r"), q("a:fld")}:
                            continue
                        text = run.findtext("a:t", default="", namespaces=NS)
                        if not text.strip():
                            continue
                        chain = self._chain(run, paragraph, shape, layout, master, default_style, is_table)
                        bullet_parents = [paragraph.find("a:pPr", NS)] + [node.getparent() for node, _ in chain]
                        for props in bullet_parents:
                            if props is None:
                                continue
                            if props.find("a:buNone", NS) is not None:
                                break
                            if any(props.find("a:" + name, NS) is not None for name in ("buChar", "buBlip", "buAutoNum")):
                                self.warn(index, name, "项目符号字体未覆盖")
                                break
                        tag, alt_tag = language_tags(chain)
                        path = run.getroottree().getpath(run)
                        for piece in split_text(text, context, tag, self.primary, body_context, shape_context, alt_tag=alt_tag):
                            if not piece["text"].strip():
                                continue
                            id_ = f"{part}|{path}|{piece['start']}:{piece['end']}"
                            self.segments.append(Segment(
                                id=id_, part=part, node=run, paragraph=paragraph, shape=shape, chain=chain,
                                theme=theme, slide=index, object_name=name, location=f"{location}段落 {p_index}",
                                context=context, editable=run.tag == q("a:r"), theme_uncertain=uncertain, **piece))
            if shape.xpath(".//a:lstStyle//a:buChar | .//a:lstStyle//a:buAutoNum | .//a:lstStyle//a:buBlip", namespaces=NS):
                self.warn(index, name, "列表样式中的项目符号字体未覆盖")

    def resolve_font(self, segment, language):
        slot = segment.font_slot
        if segment.script == "unknown":
            return None, "特殊符号或其他语种"
        for props, source in segment.chain:
            # Office may emit a:sym alongside a:latin and a:ea on ordinary
            # text. Its presence alone does not make the run a symbol run.
            symbol = props.find("a:sym", NS)
            if symbol is not None:
                face = symbol.get("typeface", "")
                if face.startswith("+") and not segment.theme_uncertain:
                    face = self._theme_font(segment.theme, face, language, segment)
                if font_key(face) in SYMBOL_FONTS:
                    return None, "专用符号字体需人工检查"
            if props.tag == q("a:fontRef"):
                index = props.get("idx")
                if index not in {"major", "minor"}:
                    continue
                value = f"+{'mj' if index == 'major' else 'mn'}-{'ea' if slot == 'ea' else 'lt'}"
            else:
                node = props.find(f"a:{slot}", NS)
                value = node.get("typeface") if node is not None else None
            if not value:
                continue
            if font_key(value) in SYMBOL_FONTS:
                return None, "符号字体需人工检查"
            if value.startswith("+"):
                if segment.theme_uncertain:
                    return None, "主题覆盖未解析"
                resolved = self._theme_font(segment.theme, value, language, segment)
                if font_key(resolved) in SYMBOL_FONTS:
                    return None, "主题符号字体需人工检查"
                return resolved, f"{source} → 主题 {value}" if resolved else "主题字体无法确定"
            return value, source
        return None, "字体继承来源无法确定"

    @staticmethod
    def _theme_font(theme, token, language, segment):
        match = re.fullmatch(r"\+(mj|mn)-(lt|ea|cs)", token)
        if theme is None or not match:
            return None
        group = "majorFont" if match[1] == "mj" else "minorFont"
        family = theme.find(f"a:themeElements/a:fontScheme/a:{group}", NS)
        if family is None:
            return None
        slot = {"lt": "latin", "ea": "ea", "cs": "cs"}[match[2]]
        node = family.find(f"a:{slot}", NS)
        if node is not None and node.get("typeface"):
            return node.get("typeface")
        if slot == "ea":
            tags = language_tags(segment.chain)
            tag = next((t for t in tags if t and language_tag(t) == language), "")
            traditional = bool({"tw", "hk", "mo", "hant"} & set(tag.lower().split("-")))
            script = {"zh": "Hant" if traditional else "Hans", "ja": "Jpan", "ko": "Hang"}.get(language)
            for font in family.findall("a:font", NS):
                if font.get("script") == script:
                    return font.get("typeface") or None
        return None

    def _block_languages(self, actions):
        """Choose a font rule per text frame. Latin text is a fallback, never a vote against CJK."""
        bodies, shapes = defaultdict(Counter), defaultdict(Counter)
        groups, slides = defaultdict(Counter), defaultdict(Counter)
        textboxes = {}
        for seg in self.segments:
            if seg.script not in TEXT_SCRIPTS:
                continue
            # A manual exception on an English fragment affects only that fragment.
            identified = "en" if seg.script == "en" else actions.get(seg.id, {}).get("language") or seg.language
            language = identified or self.primary
            weight = sum(script_of(char) in TEXT_SCRIPTS for char in seg.text)
            body = seg.paragraph.getparent()
            bodies[body][language] += weight
            shapes[seg.shape][language] += weight
            if body.tag != q("p:txBody"):
                continue  # Tables retain their existing cell-level policy.
            if body not in textboxes:
                textboxes[body] = (seg.slide, tuple(seg.shape.iterancestors(q("p:grpSp"))))
            if identified:
                slides[seg.slide][identified] += weight
                if identified != "en":
                    for group in textboxes[body][1]:
                        groups[group][identified] += weight

        def choose(counts):
            east = {lang: count for lang, count in counts.items() if lang != "en"}
            return dominant(east or counts, self.primary)

        # A group title such as 大模型 can be shorter than its English product names.
        # Only a genuine CJK majority can supply the weaker page-level hint.
        group_labels, page_labels = {}, {}
        for body, (slide, ancestors) in textboxes.items():
            if set(bodies[body]) != {"en"}:
                continue
            group = next((g for g in ancestors if g in groups), None)
            if group is not None:
                group_labels[body] = dominant(groups[group], self.primary)
            elif sum(slides[slide].values()) > 2 * slides[slide]["en"]:
                page_labels[body] = choose(slides[slide])
        return ({body: choose(counts) for body, counts in bodies.items()},
                {shape: choose(counts) for shape, counts in shapes.items()}, group_labels, page_labels)

    def _font_rule(self, seg, action, bodies, shapes, group_labels):
        if action.get("language"):
            return action["language"], "人工指定"
        if seg.script != "en" and seg.script not in FOLLOW_SCRIPTS:
            return seg.language, seg.language_source
        body = seg.paragraph.getparent()
        language = bodies.get(body)
        scope = "单元格主体" if body.tag == q("a:txBody") else "文本框主体"
        if body in group_labels:
            language, scope = group_labels[body], "组合主体"
        if seg.script == "en":
            if not language or language == "en":
                return seg.language, seg.language_source
            return language, "英文跟随" + scope
        if not language:
            language = shapes.get(seg.shape)
            scope = "表格主体" if language else "文档主要语言"
        prefix = "数字跟随" if seg.script in NUMBER_SCRIPTS else "符号跟随"
        return language or self.primary, prefix + scope

    def _apply_body_policy(self, rows, bodies, actions):
        # Collect real CJK runs first. A document or table fallback is not a
        # local body. Neither an ambiguous run nor a retained mismatch qualifies.
        body_fonts = defaultdict(dict)
        noncompliant = set()
        for seg, row in zip(self.segments, rows):
            if seg.script not in {"han", "ja", "ko"}:
                continue
            body = seg.paragraph.getparent()
            if not row["expected"] or font_key(row["actual"]) != font_key(row["expected"]):
                noncompliant.add(body)
            if row["actual"] and row["language"] == bodies.get(body):
                body_fonts[body].setdefault(font_key(row["actual"]), row["actual"])

        for seg, row in zip(self.segments, rows):
            if seg.script != "en" and seg.script not in FOLLOW_SCRIPTS:
                continue
            body = seg.paragraph.getparent()
            fonts = body_fonts.get(body)
            if not fonts:
                continue
            row["body_font"] = next(iter(fonts.values())) if len(fonts) == 1 else "多种字体"
            if (body in noncompliant or not row["editable"] or actions.get(seg.id, {}).get("language")
                    or row["status"] in {"fixed", "retained"}):
                continue
            row.update(status="skipped", reason="主体字体符合规则，保留此片段原有字体",
                       expected=None, fixable=False, can_set_target=False)

    def report(self, rules, actions=None):
        rules = validate_rules(rules)
        actions = actions or {}
        bodies, shapes, group_labels, page_labels = self._block_languages(actions)
        rows = []
        for seg in self.segments:
            action = actions.get(seg.id, {})
            language, language_source = self._font_rule(seg, action, bodies, shapes, group_labels)
            actual, source = self.resolve_font(seg, language)
            # An ungrouped label may already match the page standard. Do not
            # impose that standard on independently styled English text.
            page_language = page_labels.get(seg.paragraph.getparent())
            if (page_language and language == "en" and not action.get("language")
                    and font_key(actual) == font_key(rules[page_language])):
                language = page_language
                kind = "英文" if seg.script == "en" else ("数字" if seg.script in NUMBER_SCRIPTS else "符号")
                language_source = kind + "跟随页面主体"
            symbol_font = "符号字体" in source
            expected = rules.get(language)
            applied = bool(action.get("apply"))
            retained = bool(action.get("retain"))
            if applied:
                actual, source = expected, "本次直接修正"
            if retained:
                status, reason = "retained", "保留原样，作为例外记录"
            elif symbol_font:
                status, reason = "review", "符号字体暂不修改，请人工检查"
            elif not seg.editable:
                status, reason = "review", "动态字段暂不修改"
            elif not language:
                status, reason = "review", "请确认文字语言" if seg.script == "han" else "特殊符号或其他语种未覆盖"
            elif not actual:
                status, reason = "review", "原字体来源不明，可直接设为目标字体"
            elif font_key(actual) != font_key(expected):
                status, reason = "mismatch", "与标准字体不一致"
            else:
                status, reason = ("fixed", "已暂存修改") if applied else ("ok", "符合规则")
            fixable = seg.editable and not symbol_font and seg.script != "unknown" and bool(language) and (bool(actual) or bool(action.get("language")) or bool(action.get("confirm_target"))) and not retained
            rows.append({"id": seg.id, "slide": seg.slide, "object_name": seg.object_name,
                         "location": seg.location, "text": seg.text, "context": seg.context,
                         "language": language, "suggested_language": seg.suggested_language,
                         "language_source": language_source,
                         "embedded_latin": seg.script == "en" and language != "en" and not action.get("language"),
                         "numeric": seg.script in NUMBER_SCRIPTS, "symbol": seg.script in SYMBOL_SCRIPTS,
                         "actual": actual, "expected": expected, "font_source": source,
                         "font_slot": seg.font_slot, "body_font": None,
                         "status": status, "reason": reason, "fixable": fixable,
                         "can_set_target": bool(status == "review" and language and not actual and seg.editable
                                                and not symbol_font and seg.script != "unknown"),
                         "editable": seg.editable and not symbol_font and seg.script != "unknown", "applied": applied})
        self._apply_body_policy(rows, bodies, actions)
        counts = Counter(row["status"] for row in rows)
        unresolved = counts["mismatch"] + counts["review"]
        if not rows:
            verdict = "未发现可检查的文字" + ("，存在未覆盖内容" if self.coverage else "")
        elif unresolved:
            verdict = "还有待处理项目"
        elif counts["retained"]:
            verdict = "已检查范围内完成，存在保留项"
        elif self.coverage:
            verdict = "已检查范围内通过，存在未覆盖内容"
        else:
            verdict = "已检查范围内字体符合规则"
        return {"rows": rows, "slides": self.slides, "coverage": self.coverage, "rules": rules,
                "primary": self.primary, "summary": {"slides": len(self.slides), "segments": len(rows),
                "mismatch": counts["mismatch"], "review": counts["review"], "ok": counts["ok"],
                "fixed": counts["fixed"], "retained": counts["retained"], "skipped": counts["skipped"], "uncovered": len(self.coverage), "verdict": verdict}}

    def export(self, rules, actions):
        rules = validate_rules(rules)
        report = self.report(rules, actions)
        row_map = {row["id"]: row for row in report["rows"]}
        changes = defaultdict(list)
        for seg in self.segments:
            action = actions.get(seg.id, {})
            if not action.get("apply"):
                continue
            if not row_map[seg.id]["fixable"]:
                raise ValueError("存在无法安全修正的项目，请重新检查。")
            changes[(seg.part, seg.node.getroottree().getpath(seg.node))].append((seg, action))
        changed_parts = {}
        for (part, path), edits in changes.items():
            if part not in changed_parts:
                changed_parts[part] = deepcopy(self.xml(part))
            root = changed_parts[part]
            matches = root.getroottree().xpath(path, namespaces=NS)
            if len(matches) != 1:
                raise ValueError("文字定位失效，已停止导出。")
            original = matches[0]
            # Paths use sibling indexes. Replacements are deferred until all nodes are located.
            changes[(part, path)] = (original, edits)
        for (part, path), (original, edits) in changes.items():
            text = original.findtext("a:t", default="", namespaces=NS)
            edits = sorted(edits, key=lambda pair: pair[0].start)
            pieces = []
            cursor = 0
            for seg, action in edits:
                if seg.start > cursor:
                    pieces.append((text[cursor:seg.start], None, None, False))
                language = row_map[seg.id]["language"]
                pieces.append((text[seg.start:seg.end], language, rules[language], bool(action.get("language"))))
                cursor = seg.end
            if cursor < len(text):
                pieces.append((text[cursor:], None, None, False))
            parent, position = original.getparent(), original.getparent().index(original)
            for offset, (value, language, font, manual_language) in enumerate(pieces):
                clone = deepcopy(original)
                clone.find("a:t", NS).text = value
                clone.tail = original.tail if offset == len(pieces) - 1 else None
                if font:
                    props = clone.find("a:rPr", NS)
                    if props is None:
                        props = ET.Element(q("a:rPr"))
                        clone.insert(0, props)
                    if manual_language or (
                        language in {"zh", "ja", "ko"}
                        and language_tag(props.get("lang")) in {"zh", "ja", "ko"}
                        and language_tag(props.get("lang")) != language
                    ):
                        props.set("lang", LANG_TAGS[language])
                    # Explicit script slots prevent language-dependent font fallback.
                    for slot in ("latin", "ea"):
                        child = props.find(f"a:{slot}", NS)
                        if child is None:
                            child = ET.Element(q(f"a:{slot}"))
                            # DrawingML orders font slots before hyperlinks/extensions.
                            order = {"latin": 0, "ea": 1, "cs": 2, "sym": 3, "hlinkClick": 4, "hlinkMouseOver": 5, "rtl": 6, "extLst": 7}
                            insertion = next((i for i, n in enumerate(props) if order.get(ET.QName(n).localname, -1) > order[slot]), len(props))
                            props.insert(insertion, child)
                        child.set("typeface", font)
                        for attribute in ("panose", "pitchFamily", "charset"):
                            child.attrib.pop(attribute, None)
                parent.insert(position + offset, clone)
            parent.remove(original)
        output = BytesIO()
        with ZipFile(output, "w") as archive:
            archive.comment = self.zip.comment
            for info in self.zip.infolist():
                # ZipFile mutates each output entry. Keep the input offsets for repeat exports.
                target = copy(info)
                if info.filename in changed_parts:
                    raw = ET.tostring(changed_parts[info.filename], encoding="UTF-8", xml_declaration=True, standalone=True)
                    archive.writestr(target, raw)
                else:
                    with self.zip.open(info) as source, archive.open(target, "w") as dest:
                        copyfileobj(source, dest, length=1024 * 1024)
        data = output.getvalue()
        # Adding font tags can take an exact-limit input just above the upload cap.
        verified = Deck(data, self.primary, _verify_export=True)
        if len(verified.slides) != len(self.slides) or self._text_fingerprint() != verified._text_fingerprint():
            raise ValueError("导出校验失败：文字内容或页数发生变化。")
        # Verify patched slots directly, independently of language inference after splitting.
        for part, root in changed_parts.items():
            reopened = verified.xml(part)
            if ET.tostring(root) != ET.tostring(reopened):
                raise ValueError("导出校验失败：字体修改未完整保存。")
        # Match text offsets within paragraphs after run splitting, then check the
        # resolved typeface from the serialized output using the selected language.
        reopened_spans = defaultdict(list)
        verified_offsets = _run_offsets(verified.segments)
        for seg in verified.segments:
            paragraph_path = seg.paragraph.getroottree().getpath(seg.paragraph)
            preceding = verified_offsets[seg.node]
            reopened_spans[(seg.part, paragraph_path)].append((preceding + seg.start, preceding + seg.end, seg))
        original_offsets = _run_offsets(self.segments)
        for seg in self.segments:
            action = actions.get(seg.id, {})
            if not action.get("apply"):
                continue
            preceding = original_offsets[seg.node]
            start, end = preceding + seg.start, preceding + seg.end
            key = (seg.part, seg.paragraph.getroottree().getpath(seg.paragraph))
            spans = [(a, b, item) for a, b, item in reopened_spans[key] if a < end and b > start]
            language = row_map[seg.id]["language"]
            if not spans or any(font_key(verified.resolve_font(item, language)[0]) != font_key(rules[language]) for _, _, item in spans):
                raise ValueError("导出校验失败：部分文字的字体未符合目标规则。")
        return data, {"changed_segments": sum(bool(a.get("apply")) for a in actions.values()),
                      "verified": True, "text_unchanged": True, "slide_count": len(self.slides),
                      "remaining_mismatch": report["summary"]["mismatch"],
                      "remaining_review": report["summary"]["review"],
                      "retained": report["summary"]["retained"], "skipped": report["summary"]["skipped"], "uncovered": len(self.coverage),
                      "verdict": report["summary"]["verdict"]}

    def _text_fingerprint(self):
        relationships = self.rels("ppt/presentation.xml")
        parts = [relationships[sid.get(q("r:id"))][0] for sid in self.xml("ppt/presentation.xml").findall("p:sldIdLst/p:sldId", NS)]
        return ["".join(self.xml(part).xpath("//a:t/text()", namespaces=NS)) for part in parts]
