import pytest
from app.document_formula import detect, calculate, parse, FormulaError


def test_document_formula_parameters_and_precedence():
    formula = detect([{"page": 3, "text": "毛利率 = (收入 - 成本) / 收入 * 100"}], "规则.pdf", "sourcehash")[0]
    assert formula["parameters"] == ["成本", "收入"]
    answer = calculate(formula, {"收入": "1000", "成本": "800"})
    assert answer["result"] == "20.0"
    assert answer["formula"]["page"] == 3


@pytest.mark.parametrize("expression", ["__import__('os')", "x ** 999", "x[0]", "x.__class__", "x + True"])
def test_unsupported_formula_structure_is_rejected(expression):
    with pytest.raises(FormulaError):
        parse(expression)


def test_missing_parameters_and_zero_denominator_are_clear():
    formula = detect([{"page": 1, "text": "增长率 = (本期 - 基期) / 基期 * 100"}], "规则.txt", "hash")[0]
    with pytest.raises(FormulaError, match="参数"):
        calculate(formula, {"本期": "100"})
    with pytest.raises(FormulaError, match="分母"):
        calculate(formula, {"本期": "100", "基期": "0"})
    with pytest.raises(FormulaError, match="范围"):
        calculate(formula, {"本期": "NaN", "基期": "1"})


def test_decimal_calculation_avoids_float_rounding_artifact():
    formula = detect([{"page": 1, "text": "合计 = 数值甲 + 数值乙"}], "规则.txt", "hash")[0]
    assert calculate(formula, {"数值甲": "0.1", "数值乙": "0.2"})["result"] == "0.3"


def test_formula_with_explicit_prefix_is_detected():
    formulas = detect(
        [{"page": 2, "text": "计算公式：净销售额 = 订单金额 - 已确认退款金额。"}],
        "销售口径.md", "hash",
    )
    assert formulas[0]["name"] == "净销售额"
    assert formulas[0]["expression"] == "订单金额 - 已确认退款金额"
