"""Page-only copy of map.json, split for a faster first paint (map.json itself stays the full,
canonical file that the tools, AI chat and listing-request workflow read).
  mapc.json : map.json with addresses blanked (f[1] = 0) and latitude as 1e-5° deltas (f[3])
  addr.json : the addresses, fetched by the page in parallel and filled in when they arrive
Usage: python3 tools/split_map.py [dir]   (default: the repository root)
"""
import json, os, sys
D = sys.argv[1] if len(sys.argv) > 1 else os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
m = json.load(open(os.path.join(D, 'map.json'), encoding='utf-8'))
addr, prev = [], 0
for r in m['f']:
    addr.append(r[1]); r[1] = 0
    v = round(r[3] * 1e5); r[3] = v - prev; prev = v
dump = lambda o, p: json.dump(o, open(os.path.join(D, p), 'w', encoding='utf-8'), ensure_ascii=False, separators=(',', ':'))
dump(m, 'mapc.json'); dump(addr, 'addr.json')
print('mapc.json + addr.json', len(addr))
