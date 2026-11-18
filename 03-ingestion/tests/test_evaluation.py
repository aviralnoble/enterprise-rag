from evaluate import evidence_coverage, sufficient

def test_requires_evidence_not_only_document():
    ev=[{'document_id':'x','start_char':10,'end_char':30}]
    assert not sufficient({'document_id':'x','start_char':0,'end_char':9},ev)
    assert sufficient({'document_id':'x','start_char':0,'end_char':30},ev)
    assert not sufficient({'document_id':'y','start_char':0,'end_char':100},ev)

def test_union_coverage_does_not_double_count_overlap():
    ev=[{'document_id':'x','start_char':10,'end_char':30}]
    got=[{'document_id':'x','start_char':10,'end_char':22},
         {'document_id':'x','start_char':18,'end_char':30}]
    assert evidence_coverage(got,ev)==1.0
