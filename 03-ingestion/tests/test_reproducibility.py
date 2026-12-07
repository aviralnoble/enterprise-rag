from enterprise_rag.source_integrity import digest
from enterprise_rag.ingestion import plan_fingerprint

def test_fingerprint_stable_under_dict_order():
    a={'c05_ds1_256':[{'id':'a','text':'x','metadata':{'a':1,'b':2}}]}
    b={'c05_ds1_256':[{'metadata':{'b':2,'a':1},'text':'x','id':'a'}]}
    assert plan_fingerprint(a)==plan_fingerprint(b)
    assert digest('alpha')!=digest('beta')
