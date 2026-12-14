import unittest
from io import BytesIO
from pptx import Presentation
from pptx.util import Inches
from font_checker.engine import Deck, NS, split_text
from font_checker.session import Session, apply_action
from tests.fixtures import assert_uniform_fonts, RULES, presentation_bytes, patch_xml, font

SLIDE = 'ppt/slides/slide1.xml'


class BodySymbolsTests(unittest.TestCase):
    def test_separate_runs_and_mixed_unmarked_han(self):
        runs = ('智能生态闭环。', '|', 'AI', '＋', '18.5%', '｜', '2026', '→', '提升检索准确性，')
        deck = Deck(presentation_bytes(runs))
        rows = deck.report(RULES)['rows']
        self.assertEqual([r['text'] for r in rows], list(runs))
        for row in rows:
            self.assertEqual(row['language'], 'zh')
            self.assertEqual(row['status'], 'mismatch')
        self.assertTrue(rows[1]['symbol'])
        self.assertEqual(rows[1]['actual'], 'Wrong Latin')
        self.assertEqual(rows[5]['actual'], 'Wrong East')
        session = Session(deck, 'mixed.pptx', RULES)
        apply_action(session, {'operation':'apply_all'})
        output, verification = deck.export(RULES, session.actions)
        self.assertTrue(verification['text_unchanged'])
        reopened = Deck(output).report(RULES)['rows']
        self.assertEqual([r['status'] for r in reopened], ['ok', *['skipped'] * (len(runs) - 2), 'ok'])
        self.assertEqual(reopened[0]['actual'], RULES['zh'])
        self.assertEqual(reopened[-1]['actual'], RULES['zh'])

    def test_majority_skips_common_signs_and_kana_separator(self):
        for body, language in [('季度营业收入增长','zh'), ('売上が伸びる','ja'), ('매출 증가율','ko'), ('Revenue','en')]:
            runs = (body, ' | ', '・', '／', '¥3.1', '×', '+', '±', '→', '≥', '23%', '！', '〝')
            rows = Deck(presentation_bytes(runs)).report(RULES)['rows']
            self.assertTrue(all(row['language']==language for row in rows), rows)
            self.assertTrue(all(row['status']!='review' for row in rows))

    def test_body_and_slot_within_same_run(self):
        text = '产品业务收入 KPI / 2026 +18.5%｜同比增长 ≥ 5％'
        pieces = split_text(text, text, 'zh-CN', 'zh')
        self.assertEqual(''.join(p['text'] for p in pieces), text)
        for part in pieces:
            self.assertEqual(part['language'], 'en' if 'KPI' in part['text'] else 'zh')
        deck = Deck(presentation_bytes((text,),language='zh-CN'))
        rows = deck.report(RULES)['rows']
        actions = {r['id']:{'apply':True} for r in rows if r['symbol'] or r['numeric']}
        output, verification = deck.export(RULES, actions)
        self.assertTrue(verification['verified'])
        for row in Deck(output).report(RULES)['rows']:
            if row['symbol'] or row['numeric']:
                self.assertEqual(row['actual'], RULES['zh'])
            elif 'KPI' in row['text']:
                self.assertEqual(row['actual'], 'Wrong Latin')

    def test_symbol_fallback_cell_table_and_primary(self):
        prs = Presentation()
        slide = prs.slides.add_slide(prs.slide_layouts[6])
        table = slide.shapes.add_table(2,1,0,0,Inches(6),Inches(3)).table
        cell = table.cell(0,0).text_frame
        for p, text in [(cell.paragraphs[0], '한국어'), (cell.add_paragraph(), '|'),
                        (table.cell(1,0).text_frame.paragraphs[0], '＋')]:
            run=p.add_run()
            run.text=text
            font(run)
        out=BytesIO()
        prs.save(out)
        rows=Deck(out.getvalue()).report(RULES)['rows']
        self.assertTrue(all(row['language']=='ko' for row in rows))
        self.assertIn('单元格',rows[1]['language_source'])
        self.assertIn('表格',rows[2]['language_source'])
        standalone=Deck(presentation_bytes(('|',),language='en-US'),'ja').report(RULES)['rows'][0]
        self.assertEqual(standalone['language'],'ja')

    def test_manual_change_recalculates_symbols(self):
        deck = Deck(presentation_bytes(('東京','|','2026')))
        rows = deck.report(RULES)['rows']
        actions = {rows[0]['id']:{'language':'ja','apply':True},
                   rows[1]['id']:{'apply':True},rows[2]['id']:{'apply':True}}
        self.assertTrue(all(r['language']=='ja' for r in deck.report(RULES,actions)['rows']))
        output, _ = deck.export(RULES, actions)
        assert_uniform_fonts(self, Deck(output).report(RULES)['rows'])

    def test_unknown_original_font_explicit_bulk_and_undo(self):
        def edit(root):
            for props in root.findall('.//a:rPr', NS):
                for slot in ['ea','latin']:
                    node = props.find('a:'+slot, NS)
                    if node is not None:
                        props.remove(node)
        deck = Deck(patch_xml(presentation_bytes(('智能生态闭环。','|','2026'),language='zh-CN',table=True),SLIDE,edit))
        session = Session(deck,'table.pptx', RULES)
        rows = session.report()['rows']
        self.assertTrue(all(r['can_set_target'] and not r['actual'] for r in rows))
        with self.assertRaises(ValueError):
            apply_action(session, {'operation':'apply_all'})
        result = apply_action(session, {'operation':'set_target','ids':[r['id'] for r in rows]})
        self.assertEqual(result['summary']['fixed'],3)
        output, _ = deck.export(RULES, session.actions)
        assert_uniform_fonts(self, Deck(output).report(RULES)['rows'])
        self.assertEqual(apply_action(session,{'operation':'undo'})['summary']['review'],3)

    def test_decorative_and_symbol_fonts_still_protected(self):
        def edit(root):
            root.find('.//a:r/a:rPr/a:latin',NS).set('typeface','Wingdings')
        deck = Deck(patch_xml(presentation_bytes(('|','★','😀','Ж')),SLIDE,edit))
        session = Session(deck,'symbols.pptx',RULES)
        rows = session.report()['rows']
        self.assertTrue(all(r['status']=='review' and not r['can_set_target'] for r in rows))
        with self.assertRaises(ValueError):
            apply_action(session, {'operation':'set_target','ids':[r['id'] for r in rows]})

    def test_ordinary_symbol_slot_does_not_block_body_fonts(self):
        from lxml import etree as ET
        from font_checker.engine import q
        def edit(root):
            for index, props in enumerate(root.findall('.//a:rPr', NS)):
                ET.SubElement(props, q('a:sym')).set('typeface', '等线' if index==1 else '+mn-ea')
                props.find('a:ea',NS).set('typeface','微软雅黑')
        deck=Deck(patch_xml(presentation_bytes(('智能生态闭环。','｜','AI','+20%'),language='zh-CN'),SLIDE,edit))
        session=Session(deck,'test.pptx',RULES)
        rows=session.report()['rows']
        self.assertEqual([r['status'] for r in rows],['ok','skipped','skipped','skipped'])
        self.assertEqual([r['language'] for r in rows],['zh','zh','zh','zh'])
        with self.assertRaises(ValueError):
            apply_action(session,{'operation':'apply_all'})
        output,_=deck.export(RULES,session.actions)
        reopened=Deck(output)
        self.assertEqual(reopened.report(RULES)['rows'], rows)
        self.assertEqual(len(reopened.xml(SLIDE).findall('.//a:sym',NS)),4)

    def test_dedicated_symbol_slot_remains_protected(self):
        from lxml import etree as ET
        from font_checker.engine import q
        def edit(root):
            ET.SubElement(root.find('.//a:rPr',NS),q('a:sym')).set('typeface','Wingdings')
        row=Deck(patch_xml(presentation_bytes(('|',)),SLIDE,edit)).report(RULES)['rows'][0]
        self.assertFalse(row['editable'])
        self.assertEqual(row['status'],'review')
