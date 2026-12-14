import pytest

from app.query_constraints import extract_constraints, validate_constraint_binding
from app.nl2sql import plan
from app.elements import extract_elements
from app.semantic_validator import PlanSemanticError, validate_plan


def test_extracts_composable_catalog_backed_constraints():
    constraints = extract_constraints('加拿大客户在 2022 年购买拉丁音乐类型的销量')
    values = {(item['slot'], item['value']) for item in constraints}
    assert ('country', 'Canada') in values
    assert ('time', '2022') in values
    assert ('genre', 'Latin') in values


def test_dynamic_artist_value_comes_from_official_database_dictionary():
    constraints = extract_constraints('AC/DC 的曲目销量是多少？')
    assert any(item['field'] == 'Artist.Name' and item['value'] == 'AC/DC'
               and item['source'] == 'database_dimension_dictionary'
               for item in constraints)


def test_constraint_binding_rejects_silent_filter_loss():
    constraints = extract_constraints('拉丁音乐类型的销量是多少？')
    with pytest.raises(ValueError, match='显式条件未进入查询计划'):
        validate_constraint_binding(constraints, 'SELECT SUM(Quantity) FROM InvoiceLine', {})


def test_constraint_binding_accepts_parameterized_field_filter():
    constraints = extract_constraints('拉丁音乐类型的销量是多少？')
    checks = validate_constraint_binding(
        constraints,
        'SELECT SUM(InvoiceLine.Quantity) FROM InvoiceLine JOIN Track ON InvoiceLine.TrackId=Track.TrackId JOIN Genre ON Track.GenreId=Genre.GenreId WHERE Genre.Name=:genre',
        {'genre': 'Latin'},
    )
    assert checks and all(item['status'] == 'passed' for item in checks)


def test_deterministic_semantic_validator_rejects_removed_genre_parameter():
    question = '拉丁音乐类型的销量是多少？'
    sql_plan = plan(question)
    sql_plan.semantic_slots['explicit_constraints'] = extract_constraints(question)
    sql_plan.params = {}
    with pytest.raises(PlanSemanticError, match='Latin'):
        validate_plan(extract_elements(question), sql_plan)
