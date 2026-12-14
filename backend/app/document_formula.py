"""Detect explicit text equations and evaluate bounded arithmetic without eval."""
import ast
import hashlib
import json
import re
from decimal import Decimal, InvalidOperation, localcontext
from pathlib import Path


class FormulaError(ValueError):
    pass


def parse(expression: str):
    expression = expression.replace("×", "*").replace("÷", "/").replace("−", "-").replace("＋", "+")
    if len(expression) > 200:
        raise FormulaError("公式过长。")
    try:
        tree = ast.parse(expression.strip(), mode="eval")
    except SyntaxError as exc:
        raise FormulaError("公式结构无法识别。") from exc
    nodes = list(ast.walk(tree))
    if len(nodes) > 80 or any(not isinstance(node, (ast.Expression, ast.BinOp, ast.UnaryOp,
            ast.Add, ast.Sub, ast.Mult, ast.Div, ast.USub, ast.UAdd, ast.Name, ast.Load, ast.Constant)) for node in nodes):
        raise FormulaError("仅支持变量、数值、括号和四则运算。")
    for node in nodes:
        if isinstance(node, ast.Constant) and (type(node.value) not in (int, float) or abs(node.value) > 1e18):
            raise FormulaError("公式含不支持的常量。")
    names = sorted({node.id for node in nodes if isinstance(node, ast.Name)})
    if not names or len(names) > 10:
        raise FormulaError("公式需含 1 至 10 个输入参数。")
    return expression, tree, names


def detect(pages: list[dict], document: str, sha256: str) -> list[dict]:
    found = []
    for page in pages:
        for line in page.get("text", "").splitlines():
            match = re.fullmatch(
                r"\s*(?:[-*]\s+)?(?:计算公式\s*[：:]\s*)?"
                r"([\w\u4e00-\u9fff]{2,40})\s*[=＝]\s*(.{1,200}?)\s*[。;；]?\s*",
                line,
            )
            if not match:
                continue
            try:
                expression, _, names = parse(match[2].rstrip("。;； "))
            except FormulaError:
                continue
            identity = f"{sha256}:{page.get('page')}:{match[1]}:{expression}"
            found.append({"id": hashlib.sha256(identity.encode()).hexdigest()[:24],
                          "name": match[1], "expression": expression, "parameters": names,
                          "document": document, "page": page.get("page"), "sha256": sha256,
                          "original_text": line.strip(), "recognition": "explicit_text_equation"})
    return found


def catalog() -> list[dict]:
    from .rag import DOCS_DIR, UPLOAD_DIR
    records = []
    for path in sorted(DOCS_DIR.iterdir()):
        if path.suffix.lower() in {".txt", ".md"}:
            content = path.read_bytes()
            records.extend(detect([{"page": 1, "text": content.decode("utf-8")}], path.name,
                                  hashlib.sha256(content).hexdigest()))
    if UPLOAD_DIR.exists():
        for path in sorted(UPLOAD_DIR.glob("*.json")):
            from .ingest import load_persisted
            doc = load_persisted(path)
            if doc is None:
                continue
            records.extend(detect(doc["pages"], doc["filename"], doc["sha256"]))
    return records


def calculate(formula: dict, inputs: dict) -> dict:
    expression, tree, names = parse(formula["expression"])
    if set(inputs) != set(names):
        raise FormulaError("参数必须完整且匹配公式：" + "、".join(names))
    values = {}
    for name, value in inputs.items():
        if type(value) not in (str, int, float) or len(str(value)) > 64:
            raise FormulaError("参数必须为有限数值。")
        try:
            number = Decimal(str(value))
        except InvalidOperation as exc:
            raise FormulaError("参数必须为有限数值。") from exc
        if not number.is_finite() or abs(number) > Decimal("1e18"):
            raise FormulaError("参数超出计算范围。")
        values[name] = number

    def walk(node):
        if isinstance(node, ast.Expression):
            return walk(node.body)
        if isinstance(node, ast.Name):
            return values[node.id]
        if isinstance(node, ast.Constant):
            return Decimal(str(node.value))
        if isinstance(node, ast.UnaryOp):
            value = walk(node.operand)
            return -value if isinstance(node.op, ast.USub) else value
        left, right = walk(node.left), walk(node.right)
        if isinstance(node.op, ast.Add):
            value = left + right
        elif isinstance(node.op, ast.Sub):
            value = left - right
        elif isinstance(node.op, ast.Mult):
            value = left * right
        else:
            if right == 0:
                raise FormulaError("分母为零，无法计算。")
            value = left / right
        if abs(value) > Decimal("1e18"):
            raise FormulaError("中间结果超出计算范围。")
        return value

    with localcontext() as ctx:
        ctx.prec = 28
        value = walk(tree)
    substituted = expression
    for name in sorted(values, key=len, reverse=True):
        rendered = f"{values[name]:.2f}"
        substituted = re.sub(
            rf"(?<![\w\u4e00-\u9fff]){re.escape(name)}(?![\w\u4e00-\u9fff])",
            rendered,
            substituted,
        )
    return {"formula": formula, "inputs": {name: str(value) for name, value in values.items()},
            "expression": substituted, "substituted": substituted,
            "result": str(value), "precision": "Decimal, 28 significant digits",
            "explanation": "按已识别原文公式和用户确认参数计算；单位以原文为准。"}
