"""Replay the supplied examples against a development server and practice DB only."""
import json
import os
from pathlib import Path
import sys
from urllib.request import Request, urlopen
from time import monotonic


def post(route,data,timeout):
    start = monotonic()
    request = Request('http://127.0.0.1:8000/'+route,json.dumps(data).encode(),
                      {'Content-Type':'application/json'})
    with urlopen(request,timeout=timeout) as response:
        assert response.status==200
        result = json.load(response)
    assert monotonic()-start < timeout
    return result


if __name__=='__main__':
    source = post('connect',{'db_url':os.environ['PRACTICE_URL']},60)['source_id']
    assert isinstance(source,str) and source
    examples = json.loads((Path(sys.argv[1])/'practice_examples.json').read_text(encoding='utf8'))
    correct = 0
    for ex in examples:
        result = post('chat',dict(source_id=source,session_id=ex['session_id'],message=ex['message']),30)
        assert type(result['handoff']) is bool and isinstance(result['answer'],str)
        assert 0<len(result['answer'])<=1000
        correct += result['handoff']==ex['handoff']
        print(ex['no'],ex['message'],'\nActual:',result['answer'],'\nExpected:',ex['expected_answer'],'\n')
    print('Handoff decisions only:',correct,'/',len(examples))
