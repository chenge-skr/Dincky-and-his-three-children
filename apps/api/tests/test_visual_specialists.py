from app.services import visual_latex, visual_model_evidence
import pytest


def test_advanced_latex_integrals_matrix_and_sum():
    pytest.importorskip('lark')
    integral = visual_latex.parse(r'\int_{0}^{1}x^{2}\,dx')
    assert integral['status'] == 'specialist_computed' and integral['result'] == '1/3'
    antiderivative = visual_latex.parse(r'\int x^2 dx=\frac{x^3}{3}+C')
    assert antiderivative['status'] == 'specialist_identity'
    assert visual_latex.parse(r'\sum_{k=1}^{5}k^2')['result'] == '55'
    assert visual_latex.parse(r'\frac{d}{dx}x^3')['result'] == '3*x**2'
    assert visual_latex.parse(r'\int_{-3}^{3}\sqrt{9-x^2}\,dx')['result'] == '9*pi/2'
    assert visual_latex.parse(r'\int_{-\pi}^{\pi}\frac{\sin^3 x}{1+x^2}\,dx')['result'] == '0'
    assert visual_latex.parse(r'\int_{a}^{a} f(x)dx=0')['status'] == 'specialist_identity'
    matrix = visual_latex.parse(r'\left[\begin{array}{cc}{1}&{}&{2}\\{3}&{}&{4}\\\end{array}\right]')
    assert matrix['shape'] == [2, 2] and matrix['determinant'] == '-2' and matrix['inverse'][0] == ['-2', '1']
    assert visual_latex.parse(r'2^{99999999}')['status'] == 'recognized_unparsed'


def test_chart_table_does_not_invent_invalid_values():
    table = visual_model_evidence.parse_table('TITLE | Experiment <0x0A> label | count <0x0A> A | 10 <0x0A> B | 30 <0x0A> C | 20')
    assert table['title'] == 'Experiment' and table['series'][0]['values'][1] == {'label': 'B', 'value': 30.0, 'unit': ''}
    assert visual_model_evidence.parse_table('x | y <0x0A> A | 10 | 20 <0x0A> B | 30') is None
    assert visual_model_evidence.parse_table('x | y <0x0A> A | 10 <0x0A> A | 30') is None
