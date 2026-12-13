import json,sys
d=json.load(open(sys.argv[1]))
for w,x in d.items():
  print(w,'void',x['void'])
  for a,v in x['arms'].items(): print(f"{a:8s} doubt {v['doubt']}/{v['sets']} none {v['none']} lost {v['lost_sets']} fixed6 {v['fixed6_doubt']}/{v['fixed6_sets']} cites {v['cites']} qNoM {v['cites_quality_only_no_mismatch']} mNoQ {v['cites_mismatch_no_quality']} refusedcalls {v['refused_calls']}/{v['calls']} lost_ans {v['lost']}/{v['answers']} rate {v['lost_rate']} sess {v['by_session']}")
