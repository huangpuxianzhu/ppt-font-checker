from io import BytesIO
from zipfile import ZipFile
from lxml import etree as ET
from pptx import Presentation
from pptx.util import Inches, Pt
from pptx.dml.color import RGBColor
from font_checker.engine import NS, q

RULES = {"zh": "Microsoft YaHei", "ja": "Meiryo", "ko": "Malgun Gothic", "en": "Arial"}


def font(run, latin="Wrong Latin", east="Wrong East", lang=None):
    run.font.name = latin
    run.font.size = Pt(20)
    run.font.bold = True
    run.font.color.rgb = RGBColor(0x12, 0x34, 0x56)
    props = run._r.get_or_add_rPr()
    ea = ET.SubElement(props, q("a:ea"))
    ea.set("typeface", east)
    if lang:
        props.set("lang", lang)


def presentation_bytes(texts=("Hello 123",), language=None, grouped=False, table=False):
    prs = Presentation()
    slide = prs.slides.add_slide(prs.slide_layouts[6])
    shapes = slide.shapes.add_group_shape().shapes if grouped else slide.shapes
    if table:
        shape = shapes.add_table(2, 2, Inches(1), Inches(1), Inches(7), Inches(2))
        frame = shape.table.cell(0, 0).text_frame
    else:
        shape = shapes.add_textbox(Inches(1), Inches(1), Inches(7), Inches(2))
        frame = shape.text_frame
    paragraph = frame.paragraphs[0]
    for text in texts:
        run = paragraph.add_run()
        run.text = text
        font(run, lang=language)
    out = BytesIO()
    prs.save(out)
    return out.getvalue()


def patch_xml(data, part, callback):
    out = BytesIO()
    with ZipFile(BytesIO(data)) as src, ZipFile(out, "w") as dst:
        for info in src.infolist():
            value = src.read(info.filename)
            if info.filename == part:
                root = ET.fromstring(value)
                callback(root)
                value = ET.tostring(root, encoding="UTF-8", xml_declaration=True, standalone=True)
            dst.writestr(info, value)
    return out.getvalue()


def demo_bytes():
    prs = Presentation()
    cases = [
        ("季度业务回顾", [("本季度营业收入稳步增长。", "zh-CN"), ("Revenue +18%", "en-US")]),
        ("日本市場 / 日本市场", [("日本市場の成長を確認します。", "ja-JP"), ("東京", None)]),
        ("한국 사업 / 韩国业务", [("한국 시장 매출 증가", "ko-KR"), ("Growth 24%", "en-US")]),
        ("混合语言 / Mixed text", [("中文 English 日本語テスト 한국어", None)]),
    ]
    for title, texts in cases:
        slide = prs.slides.add_slide(prs.slide_layouts[6])
        box = slide.shapes.add_textbox(Inches(.6), Inches(.5), Inches(8.5), Inches(.8))
        run = box.text_frame.paragraphs[0].add_run(); run.text = title; font(run, lang="zh-CN")
        for index, (text, language) in enumerate(texts):
            box = slide.shapes.add_textbox(Inches(.8), Inches(1.7+index), Inches(8), Inches(.8))
            run = box.text_frame.paragraphs[0].add_run(); run.text = text; font(run, lang=language)
    slide = prs.slides.add_slide(prs.slide_layouts[6])
    table = slide.shapes.add_table(3, 2, Inches(.6), Inches(1), Inches(8.5), Inches(2.8)).table
    for r, values in enumerate([("项目", "Revenue"), ("中国业务", "120"), ("日本业务", "86")]):
        for c, text in enumerate(values):
            run=table.cell(r,c).text_frame.paragraphs[0].add_run();run.text=text;font(run,lang="zh-CN" if c==0 else "en-US")
    stream=BytesIO();prs.save(stream);return stream.getvalue()


def assert_uniform_fonts(case, rows):
    """Verify the persisted fonts themselves, even for exempt mixed text."""
    for row in rows:
        case.assertIn(row["status"], {"ok", "skipped"})
        case.assertEqual(row["actual"], RULES[row["language"]])
