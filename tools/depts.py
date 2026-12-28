"""診療科（標榜科）ごとの施設データを作る。

  python3 -I tools/depts.py <医療情報ネットの施設票> <同 診療科・診療時間票> <geo.json>

厚生労働省「医療情報ネット」オープンデータから、専門医の名簿に勤務先がない9科について
「その科を届け出ている施設」を取り出す（専門医の在籍を示すものではない）。
  dept_h.json      病院（9科まとめて1つ）
  dept_c_<科>.json 診療所（表示するときだけ読む）
行: 地図に既にある施設は [施設番号]、ない施設は [名前, 住所, 県, 緯度, 経度, 市区町村の番号, 病床数]。
病院の行の先頭には科のビットが付く。施設番号は map.json の並び順なので、map.json を変えたら必ず作り直す。
"""
import collections, csv, glob, json, os, re, sys
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from surg_rosters import keys, km, nfkc, nz, PREFS
from merge_facs import HOSP, alike, num_sig

ROOT = os.path.join(os.path.dirname(os.path.abspath(__file__)), '..')
DEPTS = [  # 届出の診療科目名に当てはまるもの
    ('gi', r'消化器(・移植|・乳腺)?外科|(胃腸|食道|大腸|肝臓|肝胆膵|膵臓|胆のう|腹部|胃)[^，、]*外科', '気管食道'),
    ('tho', r'呼吸器(・乳腺)?外科|胸部外科', None),
    ('uro', r'泌尿器', None),
    ('obg', r'産婦人科|産科|婦人科', '美容'),
    ('ent', r'耳鼻', None),
    ('derm', r'皮膚(泌尿器)?科', '美容'),
    ('eye', r'眼科', None),
    ('brst', r'乳腺[^，、]*外科|外科（乳腺', None),
    ('ped', r'小児外科', None),
]


def main(od, sp, geo):
    J = lambda n: json.load(open(os.path.join(ROOT, n), encoding='utf-8'))
    F, sr, geo = J('map.json')['f'], J('search.json'), json.load(open(geo, encoding='utf-8'))
    muni = collections.defaultdict(list)
    for i, r in enumerate(F):
        g = sr['g'][i]
        if g and g[0] >= 0 and g[0] not in muni[r[2]]:
            muni[r[2]].append(g[0])
    for p in muni:
        muni[p].sort(key=lambda g: -len(sr['placesJa'][g]))
    names, sigs = collections.defaultdict(list), collections.defaultdict(list)
    for i, r in enumerate(F):
        for k in set(keys(r[0])[:4]):
            names[r[2], k].append(i)
        sigs[r[2], num_sig(r[1])].append(i)

    cell = collections.defaultdict(list)
    for i, r in enumerate(F):
        cell[r[2], int(r[3] * 100), int(r[4] * 100)].append(i)

    def near(p, la, ln):
        return [i for u in (-1, 0, 1) for w in (-1, 0, 1) for i in cell[p, int(la * 100) + u, int(ln * 100) + w] if km((la, ln), F[i][3:5]) < .3]

    bits, cache = collections.defaultdict(int), {}
    for f in glob.glob(os.path.join(sp, '**', '*speciality_hours*.csv'), recursive=True):
        for x in csv.DictReader(open(f, encoding='utf-8-sig')):
            n = x['診療科目名']
            if n not in cache:
                cache[n] = 0
                for part in re.split('[，、\u3000]', nfkc(n)):
                    for b, (_, y, no) in enumerate(DEPTS):
                        if '歯' not in part and re.search(y, part) and not (no and re.search(no, part)):
                            cache[n] |= 1 << b
            if cache[n]:
                bits[x['ID']] |= cache[n]

    osig = collections.Counter()  # 同じ番地にある病院の数（改称の判定に使う）
    for f in glob.glob(os.path.join(od, '**', '01-1*facility_info*.csv'), recursive=True):
        for x in csv.DictReader(open(f, encoding='utf-8-sig')):
            p = int(x['都道府県コード']); a = nfkc(x['所在地'])
            osig[p, num_sig(a if a.startswith(PREFS[p - 1]) else PREFS[p - 1] + a)] += 1

    ren = []
    hosp, clin, st = {}, [{} for _ in DEPTS], collections.Counter()
    for f in sorted(glob.glob(os.path.join(od, '**', '*facility_info*.csv'), recursive=True)):
        H = os.path.basename(f).startswith('01-1'); T = 'h' if H else 'c'
        beds = None
        for x in csv.DictReader(open(f, encoding='utf-8-sig')):
            v = bits.get(x['ID'], 0)
            if not v:
                continue
            st[T] += 1
            n, a, p = nfkc(x['正式名称']), nfkc(x['所在地']), int(x['都道府県コード'])
            try:
                la, ln = float(x['所在地座標（緯度）']), float(x['所在地座標（経度）'])
            except ValueError:
                la = ln = 0
            if la < 1 and x['所在地'] in geo:
                la, ln = geo[x['所在地']][:2]
            pos = 24 < la < 46 and 122 < ln < 146
            a = a if a.startswith(PREFS[p - 1]) else PREFS[p - 1] + a
            sg = num_sig(a)
            c = [i for k in keys(x['正式名称'])[:4] for i in names[p, k] if (km((la, ln), F[i][3:5]) < 1 if pos else num_sig(F[i][1]) == sg)]
            if not c and sg:
                c = [i for i in sigs[p, sg] if (not pos or km((la, ln), F[i][3:5]) < 3) and alike(n, F[i][0])]
            if not c and pos and H:  # 病院：すぐ近くのよく似た名前
                c = [i for i in near(p, la, ln) if HOSP.search(F[i][0]) and alike(n, F[i][0])]
            if not c and pos and H and len(sg) > 2 and osig[p, sg] == 1:  # 改称・長い正式名：同じ番地に病院が1つだけ
                c = [i for i in sigs[p, sg] if km((la, ln), F[i][3:5]) < .15 and re.search('(病院|センター)$', F[i][0])]
                if c:
                    ren.append((n, F[c[0]][0]))
            if c:
                i = min(set(c), key=lambda i: km((la, ln), F[i][3:5]) if pos else 0)
                key, row = i, [i]; st[T + ' 既存'] += 1
            elif pos:
                beds = beds or [q for q in x if '床' in q and '合計' in q]
                bd = x[beds[0]] if beds else ''
                g = next((g for g in muni[p] if nz(a[len(PREFS[p - 1]):]).startswith(nz(sr['placesJa'][g]))), -1)
                key, row = x['ID'], [n, a, p, round(la, 5), round(ln, 5), g, int(bd) if str(bd).isdigit() else 0]; st[T + ' 新規'] += 1
                st[T + ' 市区町村不明'] += g < 0
            else:
                st[T + ' 位置不明'] += 1; continue
            if H:
                hosp[key] = [v | (hosp[key][0] if key in hosp else 0)] + row
            else:
                for b in range(len(DEPTS)):
                    if v >> b & 1:
                        clin[b][key] = row
    # 病院としても載っている施設は、診療所の側に重ねて出さない
    for b in range(len(DEPTS)):
        clin[b] = [r for k, r in clin[b].items() if not (k in hosp and hosp[k][0] >> b & 1)]

    def out(name, o):
        with open(os.path.join(ROOT, name), 'w', encoding='utf-8') as w:
            json.dump(o, w, ensure_ascii=False, separators=(',', ':'))
    H = list(hosp.values())
    cnt = {k: [sum(r[0] >> b & 1 for r in H), len(clin[b])] for b, (k, _, _) in enumerate(DEPTS)}
    out('dept_h.json', {'keys': [d[0] for d in DEPTS], 'nf': len(F), 'cnt': cnt, 'v': H})
    for b, (k, _, _) in enumerate(DEPTS):
        out(f'dept_c_{k}.json', clin[b])
    print(dict(st)); print(cnt); print('同じ番地で結び付けた病院', len(ren), ren[:40])
    print('当てはめた科目名', {d[0]: [n for n, v in cache.items() if v >> b & 1][:14] for b, d in enumerate(DEPTS)})
    print('既存にない大きい病院', [r[1] for r in sorted((r for r in H if len(r) > 2), key=lambda r: -r[7])[:25]])


if __name__ == '__main__':
    main(*sys.argv[1:4])
