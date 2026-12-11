import json,sys,unittest
from pathlib import Path
ROOT=Path(__file__).resolve().parents[1];sys.path.insert(0,str(ROOT))
from paperbridge.rich_contract import validate_engine_response,validate_text

class TestRichContract(unittest.TestCase):
    def test_greek_variables_and_distinct_variants_cannot_be_dropped_or_substituted(self):
        validate_text('ρ is the mass and ϕ is the angle.','ρ 是质量，ϕ 是角度。')
        for output in ('质量与角度。','p 是质量，ϕ 是角度。','ρ 是质量，φ 是角度。'):
            with self.assertRaisesRegex(ValueError,'希腊变量'):validate_text('ρ is the mass and ϕ is the angle.',output)
        validate_text('𝑥 is the displacement.','𝑥 是位移。')
        with self.assertRaisesRegex(ValueError,'数学字形'):validate_text('𝑥 is the displacement.','x 是位移。')
    def test_fullwidth_equation_parentheses_preserve_citation_identity(self):
        validate_text('Equations (6) and (7) use the corresponding model.','方程（6）和（7）采用对应模型。')
        with self.assertRaises(ValueError):validate_text('Equations (6) and (7) use the model.','方程（6）和（8）采用该模型。')
    def test_missing_reference_kind_is_rejected_but_normal_words_are_allowed(self):
        with self.assertRaises(ValueError):validate_text('calculated from Eq.9,','9的力平衡计算得出。9，')
        validate_text('calculated from Eq.9,','可由式9的力平衡关系计算得出，')
        validate_text('See Fig. 7b.','如7b所示。')
        validate_text('This section describes a printable modular hand.','本节介绍可打印的模块化机器手。')
        validate_text('Fig. 1a and Fig. 1b show stable I/O.','图1a与1b显示稳定的输入输出。')

    def test_reordered_paragraphs_with_intact_formulas_are_valid(self):
        inputs=[{'id':0,'input':'Force {v1}'},{'id':1,'input':"<style id='2'>sensor</style>"}]
        response=[{'id':1,'output':"<style id='2'>传感器</style>"},{'id':0,'output':'力 {v1}'}]
        validate_engine_response('Trusted instructions\n## Here is the input:\n'+json.dumps(inputs),json.dumps(response))

    def test_missing_duplicated_or_changed_formula_is_rejected(self):
        for translated in ('力','力 {v1} {v1}','力 {v2}'):
            with self.subTest(translated=translated),self.assertRaises(ValueError):validate_text('Force {v1}',translated)

    def test_duplicate_ids_or_missing_output_are_rejected(self):
        prompt='## Here is the input:\n'+json.dumps([{'id':0,'input':'force'},{'id':1,'input':'sensor'}])
        for output in ([{'id':0,'output':'力'},{'id':0,'output':'传感器'}],[{'id':0,'output':'力'},{'id':1,'input':'sensor'}]):
            with self.assertRaises(ValueError):validate_engine_response(prompt,json.dumps(output))

    def test_broken_style_pair_is_rejected(self):
        with self.assertRaises(ValueError):validate_text("<style id='2'>force</style>","<style id='2'>力")
        with self.assertRaises(ValueError):validate_text('Sensor','传感器 <b3>')

if __name__=='__main__':unittest.main()
