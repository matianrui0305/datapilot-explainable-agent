from math import tan, radians
from app.document_quality import assess, skew_signal


def boxes(angle):
    delta = tan(radians(angle)) * 120
    return [{'text':'经营指标金额核对', 'confidence':0.98,
             'box':[[10,y],[130,y+delta],[130,y+delta+12],[10,y+12]]} for y in (10, 50, 90)]


def test_confident_skew_has_explicit_warning_and_provenance():
    quality, _ = assess([{'page':2,'text':'经营指标金额核对'*10,'regions':boxes(7)}])
    assert quality['status'] == 'warning'
    item = quality['skew_assessment'][0]
    assert item['page'] == 2 and item['status'] == 'tilted'
    assert item['angle_degrees'] == 7
    assert any('未自动校正' in warning for warning in quality['warnings'])


def test_horizontal_and_insufficient_geometry_are_not_skew_claims():
    assert skew_signal(boxes(0))['status'] == 'near_horizontal'
    assert skew_signal(boxes(7)[:1])['status'] == 'insufficient_geometry'
    assert skew_signal([{'text':'错误几何字段','confidence':1,'box':[[float('nan'),1]]*4}])['status'] == 'insufficient_geometry'


def test_conflicting_line_angles_do_not_prompt_false_deskew():
    mixed = boxes(-8) + boxes(9)
    assert skew_signal(mixed)['status'] == 'inconsistent_geometry'
