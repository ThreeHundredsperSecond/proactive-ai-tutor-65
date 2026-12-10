"""Run from the repository root in WSL. See notebooks/checkpoint-3/README.md."""
import argparse
import csv
import hashlib
import io
import json
import statistics
import time
import urllib.request
from urllib.error import HTTPError, URLError
import zipfile
from collections import Counter, defaultdict
from pathlib import Path
from urllib.parse import urlparse

ROOT = Path(__file__).resolve().parents[1]
DATA = ROOT / 'notebooks/checkpoint-2/derived'
BASE = ROOT / 'results/checkpoint-3'
SYSTEM = ('Выбери пять разных карточек, при решении которых выполняется запрошенное действие. '
          'Расположи их по убыванию пригодности. Верни только JSON-массив из пяти строковых идентификаторов.')
OPTIONS = dict(temperature=0, seed=42, max_tokens=128, cache_prompt=False,
               response_format={'type':'json_schema','json_schema':{'name':'ranking','schema':{'type':'array','items':{'type':'string'}}}},
               chat_template_kwargs={'enable_thinking': False})
REV = '614241f622f53c4eeff9890bdc4f31cfecc418b3'
def encode(obj):
    return json.dumps(obj, ensure_ascii=False, sort_keys=True, separators=(',', ':'))

def digest(data):
    return hashlib.sha256(data).hexdigest()

def save(path, data):
    tmp = path.with_suffix(path.suffix + '.tmp')
    tmp.write_text(data, encoding='utf8')
    tmp.replace(path)

def rows(path):
    return [json.loads(line) for line in path.read_text(encoding="utf-8").splitlines()]

def lines(items):
    return ''.join(encode(item) + '\n' for item in items)

def inputs():
    archive = DATA / 'retrieval-study-results.zip'
    table = DATA / 'task-topic-kc-312.csv'
    hashes = [digest(p.read_bytes()) for p in (archive, table)]
    if hashes != ['dbcddc49b99b1ef4db05948ded51a52ffd582608365fb2af4d93bc24b50e6449',
                  '34cc19d13fb5b84b7bd75dc14ba7fd229ea625240303d1f5a036a5a1811fadb4']:
        raise ValueError('Input snapshot differs from checkpoint 3')
    with zipfile.ZipFile(archive) as z:
        ids = json.loads(z.read('source-data/split.json'))['candidate_ids']
        tasks = {r['task_id']: r for r in map(json.loads,z.read('source-data/tasks.jsonl').splitlines())}
        env = json.loads(z.read('environment.json'))
        assert env['candidate_ids'] == ids and env['e5_revision'] == REV
        passages = json.loads(z.read('model-inputs.json'))['E5_candidates_plain']
        assert passages == ['passage: Условие: ' + tasks[i]['condition_text'] for i in ids]
        vectors = z.read('e5-embeddings.npz')
    lookup = {i.lower():i for i in ids}
    labels, names = defaultdict(set), defaultdict(set)
    with table.open(encoding='utf-8-sig', newline='') as f:
        for row in csv.DictReader(f):
            i, kc = lookup.get(row['task_id'].lower()), row['catalog_kc_id'].strip()
            if i and kc:
                labels[i].add(kc)
                names[kc].add(row['kc_name'])
    counts = Counter(k for ks in labels.values() for k in ks)
    queries = {k:'Подбери задачи, в решении которых нужно выполнить действие: ' + min(names[k])
               for k in sorted(counts) if counts[k] >= 5}
    assert (len(lookup),len(labels),len(queries),counts['linear_equation']) == (280,215,32,24)
    return ids, tasks, labels, queries, vectors, hashes

def encode_queries(texts):
    import torch
    from transformers import AutoModel, AutoTokenizer
    from huggingface_hub import snapshot_download
    model_dir = snapshot_download('intfloat/multilingual-e5-small',revision=REV,allow_patterns=['config.json','model.safetensors','tokenizer*.json','special_tokens_map.json','sentencepiece.bpe.model'],local_files_only=True)
    tok = AutoTokenizer.from_pretrained(model_dir)
    model = AutoModel.from_pretrained(model_dir).eval()
    torch.set_num_threads(4)
    emb = []
    with torch.inference_mode():
        for start in range(0,len(texts),8):
            batch = tok(texts[start:start+8],padding=True,truncation=True,max_length=512,return_tensors='pt')
            h = model(**batch).last_hidden_state
            mask = batch.attention_mask.unsqueeze(-1)
            emb.extend(torch.nn.functional.normalize((h*mask).sum(1)/mask.sum(1)).numpy())
    return emb

def retrieve(out):
    ids,tasks,labels,queries,vectors,hashes = inputs()
    save(out/'queries.jsonl',lines(dict(skill=k,query=v) for k,v in queries.items()))
    save(out/'labels.jsonl',lines(dict(task=i,skills=sorted(s)) for i,s in sorted(labels.items())))
    import numpy as np
    emb = encode_queries(['query: '+q for q in queries.values()])
    with np.load(io.BytesIO(vectors), allow_pickle=False) as arr:
        matrix = arr['candidates_plain']
    assert matrix.shape == (280,384) and np.allclose(np.linalg.norm(matrix,axis=1),1)
    pool = [j for j,i in enumerate(ids) if i in labels]
    result = []
    for (skill,query), vec in zip(queries.items(),emb,strict=True):
        scores = matrix @ vec
        order = sorted(pool,key=lambda j:(-float(scores[j]),ids[j]))[:20]
        cards = [dict(id=f'{rank:02}',task=ids[j],score=float(scores[j]),
                      condition=tasks[ids[j]]['condition_text'],steps=tasks[ids[j]]['steps'])
                 for rank,j in enumerate(order,1)]
        result.append(dict(skill=skill,query=query,cards=cards))
    save(out/'candidates.jsonl',lines(result))
    save(out/'retrieval.json',encode(dict(input_sha256=hashes,e5_revision=REV,pool=215,skills=32)))
    print('E5 ready: 32 × 20',flush=True)

def api(base, path, body=None):
    req = urllib.request.Request(base+path,data=None if body is None else encode(body).encode(),
                                 headers={'Content-Type':'application/json'})
    with urllib.request.urlopen(req,timeout=900) as r:
        return json.load(r)

def messages(item,mode):
    cards = [{k:c[k] for k in (('id','condition','steps') if mode=='B' else ('id','condition'))}
             for c in item['cards']]
    return [dict(role='system',content=SYSTEM),dict(role='user',content=encode(dict(goal=item['query'],cards=cards)))]

def parsed(content):
    try:
        ids = json.loads(content)
    except (ValueError,TypeError):
        return []
    valid = [f'{i:02}' for i in range(1,21)]
    return ids if isinstance(ids,list) and len(ids)==5 and all(i in valid for i in ids) and len(set(ids))==5 else []

def case_id(item):
    return item.get("case_id", item["skill"])

def run(out,args):
    items = rows(out/'candidates.jsonl')
    props = api(args.endpoint,'/props')
    models = api(args.endpoint,'/v1/models')['data']
    model = args.model or models[0]['id']
    assert model in [m['id'] for m in models]
    ctx = props['default_generation_settings']['n_ctx']
    config = dict(model=model,context=ctx,options=OPTIONS,build=props['build_info'],
                  template=props['chat_template'],system=SYSTEM,endpoint=args.endpoint,
                  hardware='WSL2 Ubuntu-24.04, RTX 3060 12 GB',model_file=props['model_path'],
                  candidates_sha256=digest((out/'candidates.jsonl').read_bytes()),
                  retrieval=json.loads((out/'retrieval.json').read_text()),scope=args.scope)
    manifest = out/'manifest.json'
    if manifest.exists() and json.loads(manifest.read_text()) != config:
        raise ValueError('Run configuration changed. Choose a new --output.')
    save(manifest,encode(config))
    lengths = []
    for item in items:
        for mode in 'AB':
            chat = messages(item,mode)
            rendered = api(args.endpoint,'/apply-template',dict(messages=chat,chat_template_kwargs=OPTIONS['chat_template_kwargs']))['prompt']
            nt = len(api(args.endpoint,'/tokenize',dict(content=rendered,add_special=True,parse_special=True))['tokens'])
            lengths.append(dict(case_id=case_id(item),skill=item['skill'],mode=mode,tokens=nt))
    save(out/'lengths.jsonl',lines(lengths))
    longest = max(lengths,key=lambda x:x['tokens'])
    print('Longest input:',longest,'window:',ctx,flush=True)
    if longest['tokens'] + OPTIONS['max_tokens'] > ctx:
        raise ValueError('Increase server context and choose new output.')
    pilot = longest['case_id']
    jobs = [(item,mode) for n,item in enumerate(items) if args.scope=='full' or case_id(item)==pilot
            for mode in ('AB' if n%2==0 else 'BA')]
    def request(chat):
        return dict(model=model,messages=chat,**OPTIONS)
    api(args.endpoint,'/v1/chat/completions',request([dict(role='user',content='Верни пустой JSON-массив.')]))
    (out/'responses').mkdir(exist_ok=True)
    elapsed_times = []
    for n,(item,mode) in enumerate(jobs,1):
        key = case_id(item)+'-'+mode
        path = out/'responses'/(key+'.json')
        payload = request(messages(item,mode))
        if path.exists() and json.loads(path.read_text())['input']==payload:
            print(f'[{n}/{len(jobs)}] {key} saved',flush=True)
            continue
        print(f'[{n-1}/{len(jobs)}] {key} generating…',flush=True)
        for attempt in range(1,4):
            start = time.monotonic()
            try:
                raw = api(args.endpoint,'/v1/chat/completions',payload)
                break
            except (URLError, TimeoutError, ConnectionError) as e:
                save(out/(key+'.error.json'),encode(dict(input=payload,error=str(e),attempt=attempt)))
                if attempt==3 or isinstance(e,HTTPError) and e.code<500:
                    raise
                print(f'Transport error: {e}; retrying {key}',flush=True)
                time.sleep(3*attempt)
        elapsed = time.monotonic()-start
        ids = parsed(raw['choices'][0]['message']['content'])
        save(path,encode(dict(case_id=case_id(item),source_task_id=item.get('source_task_id'),skill=item['skill'],mode=mode,input=payload,raw=raw,ids=ids,
                              status='ok' if ids else 'format_error',seconds=elapsed,order=n)))
        elapsed_times.append(elapsed)
        filled = n*20//len(jobs)
        bar = '#' * filled + '-' * (20-filled)
        eta = (len(jobs)-n)*statistics.mean(elapsed_times)/60
        print(f'[{bar}] {n}/{len(jobs)} · {key} · {elapsed:.1f}s · ETA {eta:.1f} min · ids={ids}',flush=True)
    save(out/'runs.jsonl',lines(json.loads(p.read_text()) for p in sorted((out/'responses').glob('*.json'))))

def score(out):
    labels = {r['task']:r['skills'] for r in rows(out/'labels.jsonl')}
    runs = {(case_id(r),r['mode']):r for r in rows(out/'runs.jsonl')}
    scores = []
    for item in rows(out/'candidates.jsonl'):
        skill = item['skill']
        if (case_id(item),'A') not in runs:
            continue
        hits = {c['id']:int(skill in labels[c['task']]) for c in item['cards']}
        for method in ('E5','A','B'):
            r = runs.get((case_id(item),method),{})
            ids = list(hits)[:5] if method=='E5' else r['ids']
            flags = [hits[i] for i in ids] or [0]*5
            p5 = sum(flags)/5
            assert p5 <= min(5,sum(hits.values()))/5
            scores.append(dict(case_id=case_id(item),source_task_id=item.get('source_task_id'),skill=skill,method=method,p5=p5,relevant20=sum(hits.values()),
                               hits=encode(flags),ids=encode(ids),status=r.get('status','ok'),seconds=r.get('seconds','')))
    expected = len(rows(out/'candidates.jsonl')) if json.loads((out/'manifest.json').read_text())['scope']=='full' else 1
    assert len(scores)==3*expected and len(runs)==2*expected
    buf=io.StringIO()
    w=csv.DictWriter(buf,fieldnames=scores[0])
    w.writeheader()
    w.writerows(scores)
    save(out/'scores.csv',buf.getvalue())
    for method in ('E5','A','B'):
        print(method,'P@5',round(statistics.mean(s['p5'] for s in scores if s['method']==method),4))

def main():
    parser=argparse.ArgumentParser()
    parser.add_argument('stage',choices=['prepare','run','score','all'])
    parser.add_argument('--scope',choices=['pilot','full'],default='pilot')
    parser.add_argument('--retrieval',choices=['goal','task'],default='goal')
    parser.add_argument('--output',type=Path)
    parser.add_argument('--endpoint',default='http://127.0.0.1:18094')
    parser.add_argument('--model')
    args=parser.parse_args()
    if urlparse(args.endpoint).hostname not in ('127.0.0.1','localhost','::1'):
        parser.error('Use a local endpoint')
    out=args.output or BASE/(('task-' if args.retrieval=='task' else '')+args.scope)
    out.mkdir(parents=True,exist_ok=True)
    import fcntl
    with (out/'.lock').open('a') as lock:
        fcntl.flock(lock,fcntl.LOCK_EX|fcntl.LOCK_NB)
        if args.stage in ('prepare','all') and not (args.stage=='all' and (out/'retrieval.json').exists()):
            if args.retrieval=='task':
                from checkpoint3_e5_queries import compare
                compare(out, prepare_qwen=True)
            else:
                retrieve(out)
        if args.stage in ('run','all'):
            run(out,args)
        if args.stage in ('score','all'):
            score(out)

if __name__=='__main__':
    main()
