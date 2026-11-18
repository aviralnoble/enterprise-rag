"""Validate fixture token lengths against the actual chosen model tokenizer."""
import argparse
from collections import defaultdict
from embeddings import Embedder
from ingest import documents

LIMITS = {'ds1': (350,550), 'ds2': (900,1300), 'ds3': (2000,3000)}

def main():
    parser = argparse.ArgumentParser()
    parser.add_argument('--strict',action='store_true',help='Fail if any source is outside the agreed length ranges')
    a = parser.parse_args()
    from transformers import AutoTokenizer
    from embeddings import MODEL_NAME, MODEL_REVISION
    tokenizer = AutoTokenizer.from_pretrained(MODEL_NAME, revision=MODEL_REVISION, use_fast=True)
    failed=[]
    for record, content in documents():
        tokens = len(tokenizer(content,add_special_tokens=False,truncation=False)['input_ids'])
        lo,hi = LIMITS[record['set_id']]
        result = 'PASS' if lo<=tokens<=hi else 'OUT_OF_RANGE'
        print(f"{record['document_id']}: {tokens} content tokens ({lo}-{hi}) {result}")
        if result!='PASS': failed.append(record['document_id'])
    print(f'Outside agreed token ranges: {len(failed)} / 30')
    if a.strict and failed:
        raise SystemExit(f'Corpus needs length adjustment before comparison: {failed}')

if __name__=='__main__': main()
