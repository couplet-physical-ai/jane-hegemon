import json,sys,subprocess
sys.path.insert(0,'/data/jane-hegemon/factory/tools')
import ptinspect as P, hashlib
for f in sys.argv[1:]:
    o=P.load(f); ts=P.walk(o)
    pi=[t for t in ts if '.pi.' in t['key']]
    v=[t for t in ts if '.v.' in t['key']]
    other=[(t['key'],t['shape']) for t in ts if t not in pi and t not in v]
    w=[t['shape'] for t in pi if t['key'].endswith('weight')]
    dims=[w[0][1]]+[s[0] for s in w]
    print(json.dumps({"f":f,"sha":hashlib.sha256(open(f,'rb').read()).hexdigest(),"pi_dims":dims,"pi_params":sum(t['numel'] for t in pi),"v_params":sum(t['numel'] for t in v),"other":other,"dtype":sorted(set(t['dtype'] for t in ts)),"meta":{k:v for k,v in P.meta(o).items() if not k.startswith('state_dict')}}))
