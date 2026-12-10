import sys,tempfile,unittest
from pathlib import Path
ROOT=Path(__file__).resolve().parents[1]
sys.path[:0]=[str(ROOT),str(ROOT/'.deps')]
import pymupdf as fitz
from paperbridge.pdf_links import rebuild_links,copy_link,visible_chars,citations,locate
from paperbridge.professional import finish_outputs

class TestLinks(unittest.TestCase):
    def test_word_boundaries_section_abbreviations_and_implicit_panels(self):
        old='Sect. 2; Sects. 3 and 4; Eqs. 2 and 3; Eq. 6 where x; Eq. 9 is valid; Fig. 7a; Fig. 7b.'
        new='第2节；第3节与第4节；公式2与3；式6中x；式9成立；图7a；如7b所示。'
        with fitz.open() as source,fitz.open() as target:
            a=source.new_page(width=900);b=target.new_page(width=900)
            a.insert_text((20,100),old,fontsize=10)
            b.insert_text((30,200),new,fontname='china-s',fontsize=10)
            expected=['section:2','section:3','section:4','equation:2','equation:3','equation:6','equation:9','figure:7','figure:7']
            self.assertEqual([c[2] for c in citations(visible_chars(a))],expected)
            self.assertEqual([c[2] for c in citations(visible_chars(b))],expected)
            for anchor in citations(visible_chars(a)):
                for box in anchor[3]:self.assertTrue(locate(visible_chars(a),visible_chars(b),citations(visible_chars(a)),citations(visible_chars(b)),box))

    def test_algorithm_objective_and_superscript_footnote_follow_translated_text(self):
        with fitz.open() as source,fitz.open() as target:
            a=source.new_page();b=target.new_page()
            a.insert_text((30,100),'Algorithms 3 and 4; Objective 8.',fontsize=11)
            b.insert_text((140,180),'算法3和4；目标函数8。',fontname='china-s',fontsize=11)
            for label in ('3','4','8'):
                a.insert_link({'kind':fitz.LINK_GOTO,'from':a.search_for(label)[0],'page':0,'to':fitz.Point(30,500+int(label))})
            a.insert_text((30,150),'As discussed',fontsize=11)
            end=a.search_for('discussed')[0].x1
            a.insert_text((end,147),'7',fontsize=7)
            a.insert_text((end+4,150),'.',fontsize=11)
            b.insert_text((180,230),'如前所述',fontname='china-s',fontsize=11)
            end_target=b.search_for('如前所述')[0].x1
            b.insert_text((end_target,228),'7',fontsize=7)
            # The same digit as a subscript must not capture the footnote link.
            b.insert_text((180,280),'X',fontsize=11);b.insert_text((188,283),'7',fontsize=7)
            a.insert_link({'kind':fitz.LINK_GOTO,'from':a.search_for('7')[0],'page':0,'to':fitz.Point(30,707)})
            source.reload_page(a);a=b=None
            stats=rebuild_links(source,target,[])
            self.assertEqual(stats.get('unmatched',0),0)
            links=target[0].get_links();self.assertEqual(len(links),4)
            foot=next(l for l in links if round(l['to'].y)==707)
            self.assertGreater(foot['from'].x0,200);self.assertLess(foot['from'].y1,240)
            self.assertEqual(target[0].get_textbox(foot['from']).strip(),'7')

    def test_bare_equations_roman_outlines_and_panel_ranges_follow_text(self):
        with fitz.open() as source,fitz.open() as target:
            a=source.new_page();b=target.new_page()
            old=['From (9d), then (9b).','Sections III and IV; Table II.','See Section II-A1.','Fig. 7(d)-(f)']
            new=['根据(9d)，再由(9b)。','第III节与第IV节；表II。','参见第II-A1节。','图7(d)–(f)']
            labels=[['(9d)','(9b)'],['III','IV','II.'],['II-A1'],['(f)']]
            expected=['(9d)','(9b)','III','IV','II','II-A1','(f)']
            k=0
            for row,(text,translated) in enumerate(zip(old,new)):
                a.insert_text((30,80+row*50),text)
                b.insert_text((160,130+row*50),translated,fontname='china-s')
                for label in labels[row]:
                    box=a.search_for(label)[-1]
                    a.insert_link({'kind':fitz.LINK_GOTO,'from':box,'page':0,'to':fitz.Point(20,30+k*10)})
                    k+=1
            source.reload_page(a);a=b=None
            stats=rebuild_links(source,target,[])
            self.assertEqual(stats.get('unmatched',0),0)
            links=target[0].get_links();self.assertEqual(len(links),7)
            chars=visible_chars(target[0])
            for k,(link,label) in enumerate(zip(links,expected)):
                text=''.join(c for c,r in chars if r and (r&link['from']).get_area()>r.get_area()*.5)
                self.assertIn(label,text)
                self.assertGreater(link['from'].x0,150)
                self.assertEqual(link['to'],fitz.Point(20,30+k*10))

    def test_native_vector_button_kept_but_changed_graphic_rejected(self):
        with fitz.open() as source,fitz.open() as target:
            a=source.new_page();b=target.new_page()
            for x in (50,100):
                a.draw_circle((x,100),5,color=None,fill=(.6,.8,.2))
                a.insert_link({'kind':fitz.LINK_URI,'from':fitz.Rect(x-6,94,x+6,106),'uri':f'https://example.org/{x}'})
            b.draw_circle((50,100),5,color=None,fill=(.6,.8,.2))
            b.draw_circle((100,100),5,color=None,fill=(.1,.2,.9))
            source.reload_page(a);a=b=None
            stats=rebuild_links(source,target,[])
            self.assertEqual(stats['unmatched'],1)
            self.assertEqual(target[0].get_links()[0]['uri'],'https://example.org/50')

    def test_duplicate_form_glyphs_do_not_duplicate_citation_anchors(self):
        with fitz.open() as source,fitz.open() as target:
            source.new_page().insert_text((30,100),'See (9d).')
            b=target.new_page()
            for _ in range(2):b.show_pdf_page(b.rect,source,0)
            self.assertEqual([x[2] for x in citations(visible_chars(b))],['equation:9D'])

    def test_translated_cross_references_and_repeated_figures(self):
        with fitz.open() as source,fitz.open() as target:
            a=source.new_page(width=400,height=600);b=target.new_page(width=400,height=600)
            source.new_page(width=400,height=600);target.new_page(width=400,height=600)
            a=source[0];b=target[0]
            labels=['Fig. 2','Eq. (2)','Section 3.3','Appendix A','Fig. 2','Figs. 3 and 4']
            translated=['图2','公式（2）','第3.3节','附录A','图2','图3和图4']
            for i,(old,new) in enumerate(zip(labels,translated)):
                a.insert_text((30,80+i*45),old,fontsize=11)
                b.insert_text((150,150+i*45),new,fontname='china-s',fontsize=11)
                if i<5:a.insert_link({'kind':fitz.LINK_GOTO,'from':a.search_for(old)[-1],'page':1,'to':fitz.Point(20,40+i*10)})
            for label,dest in [('Figs. 3',100),('4',120)]:
                a.insert_link({'kind':fitz.LINK_GOTO,'from':a.search_for(label)[-1],'page':1,'to':fitz.Point(20,dest)})
            source.reload_page(a)
            a=b=None
            stats=rebuild_links(source,target,[])
            self.assertEqual(stats.get('unmatched',0),0)
            links=target[0].get_links();self.assertEqual(len(links),7)
            self.assertTrue(all(l['from'].x0>140 for l in links))
            for i,link in enumerate(links[:5]):
                self.assertAlmostEqual(link['from'].y0,target[0].search_for(translated[i])[0 if i!=4 else 1].y0,delta=.1)
                self.assertEqual(link['to'],fitz.Point(20,40+i*10))
            self.assertLess(links[-2]['from'].x1,links[-1]['from'].x0)

    def test_subnumbers_in_one_citation_keep_distinct_destinations(self):
        with fitz.open() as source,fitz.open() as target:
            a=source.new_page();b=target.new_page()
            a.insert_text((30,100),'[11,1]',fontsize=12);b.insert_text((150,200),'[11,1]',fontsize=12)
            for label,y in [('11',40),('1',80)]:
                boxes=a.search_for(label)
                a.insert_link({'kind':fitz.LINK_GOTO,'from':boxes[-1],'page':0,'to':fitz.Point(20,y)})
            source.reload_page(a)
            a=b=None
            rebuild_links(source,target,[])
            links=target[0].get_links()
            self.assertEqual(len(links),2)
            self.assertLess(links[0]['from'].x1,links[1]['from'].x0)

    def test_named_destination_pdf_coordinates_are_converted(self):
        with fitz.open() as source:
            source.new_page(width=400,height=600);source.new_page(width=400,height=600)
            names=source.get_new_xref()
            source.update_object(names,f'<< /Names [(target) [{source[1].xref} 0 R /XYZ 25 520 0]] >>')
            source.xref_set_key(source.pdf_catalog(),'Names',f'<< /Dests {names} 0 R >>')
            annot=source.get_new_xref()
            source.update_object(annot,'<< /Type /Annot /Subtype /Link /Rect [30 480 60 500] /Dest (target) >>')
            source.xref_set_key(source[0].xref,'Annots',f'[{annot} 0 R]')
            with fitz.open(stream=source.tobytes(),filetype='pdf') as reopened:
                link=reopened[0].get_links()[0]
                self.assertEqual(link['kind'],fitz.LINK_NAMED)
                copied=copy_link(link,link['from'],document=reopened)
                self.assertEqual(copied['kind'],fitz.LINK_GOTO)
                self.assertEqual(copied['to'],fitz.Point(25,80))
                right=copy_link(link,link['from'],400,400,document=reopened)
                self.assertEqual(right['to'],fitz.Point(425,80))

    def test_line_break_is_not_part_of_a_section_number(self):
        with fitz.open() as pdf:
            page=pdf.new_page()
            page.insert_text((30,100),'See Section 6.')
            page.insert_text((30,130),'2. Mechanical design')
            found=citations(visible_chars(page))
            self.assertEqual([c[2] for c in found],['section:6'])

    def test_wrapped_reference_has_separate_tight_hitboxes(self):
        with fitz.open() as source,fitz.open() as target:
            a=source.new_page();b=target.new_page()
            a.insert_text((30,100),'[12,13]')
            b.insert_text((300,200),'[12,');b.insert_text((30,225),'13]')
            ac,bc=visible_chars(a),visible_chars(b)
            boxes=locate(ac,bc,citations(ac),citations(bc),a.search_for('[12,13]')[0])
            self.assertEqual(len(boxes),2)
            self.assertLess(boxes[0].height,20);self.assertLess(boxes[1].height,20)
            self.assertGreater(boxes[0].x0,290);self.assertLess(boxes[1].x0,40)

    def test_moved_image_button_is_identified_instead_of_using_old_box(self):
        with fitz.open() as source,fitz.open() as target:
            a=source.new_page();b=target.new_page()
            pix=fitz.Pixmap(fitz.csRGB,fitz.IRect(0,0,10,10));pix.clear_with(100)
            data=pix.tobytes('png')
            a.insert_image(fitz.Rect(30,100,60,130),stream=data)
            b.insert_image(fitz.Rect(180,200,210,230),stream=data)
            a.insert_link({'kind':fitz.LINK_URI,'from':fitz.Rect(30,100,60,130),'uri':'https://example.org/logo'})
            source.reload_page(a);a=b=None
            stats=rebuild_links(source,target,[])
            self.assertEqual(stats.get('unmatched',0),0)
            self.assertEqual(target[0].get_links()[0]['from'],fitz.Rect(180,200,210,230))

    def test_named_destination_resolved_without_name_tree(self):
        link={'kind':fitz.LINK_NAMED,'page':1,'to':fitz.Point(20,30),'from':fitz.Rect(1,2,3,4),'xref':99}
        copied=copy_link(link,link['from'],400,400)
        self.assertEqual(copied['kind'],fitz.LINK_GOTO)
        self.assertEqual(copied['to'],fitz.Point(420,30))
        self.assertNotIn('xref',copied)

    def test_reflowed_repeated_citation_and_dual_destination(self):
        with tempfile.TemporaryDirectory() as temp:
            d=Path(temp);source=d/'source.pdf';translated=d/'translated.pdf'
            for path,positions in [(source,[(30,100),(30,160)]),(translated,[(150,200),(180,260)])]:
                with fitz.open() as pdf:
                    pdf.new_page(width=400,height=600);pdf.new_page(width=400,height=600)
                    p=pdf[0]
                    for point in positions:p.insert_text(point,'[11]',fontsize=12)
                    pdf[1].insert_text((30,80),'[11] Original reference')
                    if path==source:
                        for box in p.search_for('[11]'):p.insert_link({'kind':fitz.LINK_GOTO,'from':box,'page':1,'to':fitz.Point(30,80)})
                    else:p.insert_link({'kind':fitz.LINK_URI,'from':fitz.Rect(30,90,55,105),'uri':'https://stale.example'})
                    pdf.save(path)
            stats={};outputs=finish_outputs(source,translated,[],{'mode':'both','output_dir':str(d/'out')},lambda *_:None,None,stats)
            self.assertEqual(stats['relocated'],2)
            with fitz.open(outputs['chinese']) as pdf:
                links=pdf[0].get_links();self.assertEqual(len(links),2)
                for link,box in zip(links,pdf[0].search_for('[11]')):
                    self.assertEqual(link['page'],1);self.assertLess(abs(link['from'].x0-box.x0),.01)
                    self.assertGreater(link['from'].x0,100)
            with fitz.open(outputs['bilingual']) as pdf:
                links=pdf[0].get_links();self.assertEqual(len(links),4)
                right=[l for l in links if l['from'].x0>400]
                self.assertEqual(len(right),2)
                self.assertTrue(all(l['to']==fitz.Point(430,80) for l in right))

    def test_clipped_original_layer_is_not_a_visible_anchor(self):
        with fitz.open() as original,fitz.open() as translated:
            original.new_page(width=400,height=600).insert_text((30,100),'[11]')
            page=translated.new_page(width=400,height=600)
            page.show_pdf_page(fitz.Rect(0,300,400,400),original,0,clip=fitz.Rect(0,300,400,400))
            page.insert_text((180,200),'[11]')
            found=citations(visible_chars(page))
            self.assertEqual(len(found),1);self.assertGreater(found[0][3][0].x0,100)

    def test_unmatched_link_removed_instead_of_left_in_blank_area(self):
        with fitz.open() as source,fitz.open() as target:
            a=source.new_page();b=target.new_page()
            a.insert_text((30,100),'[99]');b.insert_text((30,100),'Different paragraph')
            a.insert_link({'kind':fitz.LINK_URI,'from':fitz.Rect(30,85,60,105),'uri':'https://example.com'})
            source.reload_page(a)
            stats=rebuild_links(source,target,[])
            self.assertEqual(stats['unmatched'],1);self.assertEqual(target[0].get_links(),[])

if __name__=='__main__':unittest.main()
