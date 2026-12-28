"""同じ医療機関なのに、届出の表記ゆれで別々に載っている施設を1つにまとめる。

  python3 tools/merge_facs.py <医療情報ネットCSVフォルダ>      （AUDIT=ファイル名 でまとめた組を書き出す）

まとめるもの（同じ都道府県の中だけ）
  1. 「○○大学」「○○大学医学部」「○○大学大学院医学系研究科」→ その大学の病院。
     400m以内に同じ大学の病院があればそこへ、なければ本院（○○大学病院・○○大学医学部附属病院）へ。
     看護・歯・薬・理工などの学部、研究所、保健管理室は病院ではないのでまとめない。
  2. 同じ名前の病院（法人名の有無、附属/付属などのゆれを含む）。
  3. 同じ名前の診療所で、すぐ近く（500m以内）のもの。
  4. 番地まで同じで、名前も似ているもの（法人名・略称・誤字のゆれ）。
分院・別病院はまとめない。どちらにも同じ学会の名簿で載っている同姓同名の医師は、別人として両方残す。

map.json と並び順で対応する全ファイルの番号も付け替える。何度実行してもよい。
実行後: split_map.py → build_area.py → check_data.py
"""
import collections, csv, difflib, glob, json, os, re, sys

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(ROOT, 'tools'))
from surg_rosters import CORP, GENERIC, keys, km, nfkc, nz, recount  # noqa: E402

NOT_CLINICAL = re.compile('歯|薬|看護|保健|工学|理学|農学|文学|法学|栄養|スポーツ|教育|福祉|研究所|管理|人間|環境|学生|先端|キャンパス|地区|食|株式会社|機構|本部|校$')
# 大学名だけでは本院の名前が決まらないもの
MAIN = {'順天堂大学': ['順天堂大学医学部附属順天堂医院', '順天堂医院'], '日本大学': ['日本大学医学部附属板橋病院', '日本大学板橋病院'], '東邦大学': ['東邦大学医療センター大森病院'],
        '昭和大学': ['昭和医科大学病院', '昭和大学病院'], '昭和医科大学': ['昭和医科大学病院', '昭和大学病院'], '東京医科歯科大学': ['東京科学大学病院', '東京医科歯科大学病院'],
        '東京科学大学': ['東京科学大学病院', '東京医科歯科大学病院'], '大阪市立大学': ['大阪公立大学医学部附属病院', '大阪市立大学医学部附属病院'], '慶応義塾大学': ['慶應義塾大学病院'], '慶應大学': ['慶應義塾大学病院'],
        '大阪医科大学': ['大阪医科薬科大学病院'], '福島県立大学': ['福島県立医科大学附属病院']}
MAINRE = r'大学(医学部)?(附属)?病院$'
HOSP = re.compile(r'(病院|医療センター|センター|順天堂医院)$')


# 大学名の略称・旧称、病院の旧称 → いまの名前（nz 済みの文字列に使う）
UNI = [('医大(?=[^前南北東西通]|$)', '医科大学'), ('^(?:東京)?慈恵(?:会)?医科大学', '東京慈恵会医科大学'), ('^慶[應応]大学', '慶応義塾大学'), ('^慶應', '慶応'),
       ('^昭和大学(病院(?=.))?', '昭和医科大学'), ('^藤田保健衛生大学', '藤田医科大学'), ('^東邦大学(大森|大橋|佐倉)病院', r'東邦大学医療センター\1病院'),
       ('^東京慈恵会医科大学西部医療センター$', '東京慈恵会医科大学附属第三病院'), ('^新潟大学(医学部附属|附属)?病院$', '新潟大学医歯学総合病院'),
       ('^朝日大学(歯学部)?附属村上記念病院$', '朝日大学病院'), ('^防衛医科大学病院$', '防衛医科大学校病院')]
# 大学名が変わったのに届出が旧称のままの病院（表示名も直す）
RENAME = [('^昭和大学(?=.*病院)', '昭和医科大学'), ('^藤田保健衛生大学', '藤田医科大学')]


def uni(c):
    for a, b in UNI:
        c = re.sub(a, b, c)
    return c


def base(raw):
    """病院名のゆれを吸収したキー"""
    ks = keys(raw)
    k = ks[2] if len(ks) > 2 and HOSP.search(ks[2]) else ks[0]
    c = nz(re.sub(r'^(社団|財団)', '', CORP.sub('', nz(raw))))
    c = re.sub(r'(病院|医療センター)(心臓血管|血管|循環器|呼吸器|消化器|腎臓|糖尿病|脳神経|神経|整形|形成|胸部|総合|血液|膠原病|リウマチ|外科|内科|乳腺|内分泌|耳鼻|頭頸部|泌尿器|第[一二三]).{0,16}(科|部|センター)$', r'\1', c)
    c = re.sub(r'^(.{2,10}?大学)\1', r'\1', c.replace('大学大学', '大学'))
    c = uni(c)
    m = re.match(r'^(.+?大学)(医学部)?(附属)?病院$', c)
    if m:
        return m.group(1) + '#'
    c = re.sub(r'^(.+?大学)(医学部)?(附属)?(?=.{2,}(病院|センター)$)', r'\1', c)
    return c or k


NATIONAL = re.compile('国立病院機構|労災|労働者健康|地域医療機能|赤十字|済生会')


NOT_SAME = re.compile('健診|検診|研究所|保健|訪問')


def alike(a, b):
    if bool(NOT_SAME.search(a)) != bool(NOT_SAME.search(b)):
        return False
    a, b = (re.sub('日赤', '赤十字', re.sub('[立市町村県]|国立|公立|一般|社会|地域|総合|記念', '', nz(CORP.sub('', nz(x))))) for x in (a, b))
    if min(len(a), len(b)) < 3:
        return False
    return a in b or b in a or difflib.SequenceMatcher(None, a, b).ratio() > .72


def num_sig(a):
    """住所の番地（表記ゆれを除いた数字の並び）"""
    a = nz(re.sub(r'(\d)\s*(丁目|番地?|号|の)', r'\1-', __import__('unicodedata').normalize('NFKC', a)))
    a = __import__('unicodedata').normalize('NFKC', a)
    n = re.findall(r'\d+', re.sub('-', ' ', a))
    return ''.join(n[:3])


def main(od):
    load = lambda n: json.load(open(os.path.join(ROOT, n), encoding='utf-8'))
    procs = [os.path.basename(p) for p in glob.glob(os.path.join(ROOT, 'proc_*.json'))]
    m, det, code, en, sr, ob = (load(n) for n in ('map.json', 'doctors.json', 'code.json', 'en.json', 'search.json', 'obst.json'))
    F, N = m['f'], len(m['f'])
    odn, odb = collections.Counter(), {}
    for f in glob.glob(os.path.join(od, '**', '01-1*facility_info*.csv'), recursive=True):
        for x in csv.DictReader(open(f, encoding='utf-8-sig')):
            k = int(x['都道府県コード']), base(x['正式名称'])
            odn[k] += 1
            try:
                odb[k] = (nfkc(x['正式名称']), nfkc(x['所在地']), float(x['所在地座標（緯度）']), float(x['所在地座標（経度）']))
            except ValueError:
                pass
    PJ = {n: i for i, n in enumerate(sr['placesJa'])}
    par, why = list(range(N)), {}
    docs = lambda i: len(det[i][1])

    def root(i):
        while par[i] != i:
            par[i] = par[par[i]]; i = par[i]
        return i

    def join(i, to, w):
        a, b = root(i), root(to)
        if a != b:
            par[a] = b; why[i] = w

    for r in F:
        if re.search('国立がん研究センター(研究所)?$', r[0]):  # 名簿の届出が本部名だけのもの。築地＝中央病院、柏＝東病院
            r[0] = '国立がん研究センター' + {12: '東病院', 13: '中央病院'}.get(r[2], '')
        for a, b in RENAME:
            r[0] = re.sub(a, b, r[0])
    by = collections.defaultdict(list)
    for i, r in enumerate(F):
        by[r[2], base(r[0])].append(i)
    # 大学名だけの施設が本院そのもの（病院としての行がない）なら、先に病院名へ直す
    named = []
    for i, r in sorted_f(F, det):
        n = nz(CORP.sub('', nz(r[0])))
        k = r[2], n + '#'
        if n.endswith('大学') and (r[8] or 0) >= 100 and k in odb and all(docs(j) < docs(i) and not F[j][8] for j in by.get(k, [])):
            named.append([r[2], r[0], odb[k][0], docs(i)]); r[0] = re.sub(r'^\S*法人\S+ (?=\S+$)', '', odb[k][0]); by[k].append(i)
    muni = lambda i: sr['g'][i][0]
    # 2. 同名の病院
    for (p, b), L in by.items():
        if len(L) < 2:
            continue
        L.sort(key=lambda i: -docs(i))
        hosp = b.endswith('#') or (HOSP.search(b) and max(F[i][8] or 0 for i in L) >= 20)
        if hosp and not (GENERIC.match(b) and odn[p, b] != 1):
            for i in L[1:]:
                a, c = F[i], F[L[0]]
                near = km(a[3:5], c[3:5]) < 2
                sig = num_sig(a[1]); same = len(sig) >= 3 and sig == num_sig(c[1])
                nat = bool(NATIONAL.search(a[0])) == bool(NATIONAL.search(c[0])) or muni(i) == muni(L[0]) >= 0
                if b.endswith('#') or near or same or (len(b) >= 6 and odn[p, b] <= 1 and nat):
                    join(i, L[0], '同名の病院')
    # 3. 近くの同名の施設（法人名の有無を含む）
    kk = collections.defaultdict(list)
    for i, r in enumerate(F):
        for k in set([base(r[0])] + [k for k in keys(r[0])[:3] if '大学' not in k]):
            kk[r[2], k].append(i)
    for (p, k), L in kk.items():
        L.sort(key=lambda i: -docs(i))
        for n, i in enumerate(L[1:], 1):
            for j in L[:n]:
                if km(F[i][3:5], F[j][3:5]) < .5:
                    join(i, j, '近くの同名施設'); break
    # 1. 大学 → 大学病院
    uh = collections.defaultdict(list)  # 大学の病院（分院を含む）
    for i, r in enumerate(F):
        u = re.match(r'^(.+?大学)(?!院).*(病院|医院|センター)$', nz(CORP.sub('', nz(r[0]))))
        if u and (r[8] or 0) >= 50:
            uh[r[2], u.group(1)].append(i)
    for i, r in enumerate(F):
        n = nz(CORP.sub('', nz(r[0])))
        u = re.match(r'^(.+?大学)(.*)$', n)
        if not u or re.search(r'(病院|医院|センター|クリニック|診療所|ホスピタル)', n):
            continue
        U, rest = u.groups()
        t = re.sub('医歯薬(学総合|保健)|医歯学(総合)?|医学薬学|医薬保健|医科', '医', rest)
        if NOT_CLINICAL.search(t) or (t and not re.search('医|生命|内科|外科|科学講座|大学院$', t)):
            continue
        cand = [h for v in {U, U.replace('昭和大学', '昭和医科大学')} for h in uh[r[2], v]]
        near = [h for h in cand if km(F[h][3:5], r[3:5]) < .4] if not rest else []
        mains = [h for h in cand if re.search(MAINRE, nz(F[h][0]))] or [j for x in MAIN.get(U, []) for j in by[r[2], base(x)]]
        to = max(near, key=docs) if near and not set(near) & set(mains) else max(mains, key=docs) if mains else None
        if to is not None and (near or km(F[to][3:5], r[3:5]) < 45):
            join(i, to, '大学→病院')
    # 4. 番地まで同じ場所にあり、名前も似ている施設（法人名・略称・誤字・旧字のゆれ）
    adr = collections.defaultdict(list)
    for i, r in enumerate(F):
        q = num_sig(r[1])
        if len(q) >= 3:
            adr[r[2], q].append(i)
    for L in adr.values():
        for x, i in enumerate(L):
            for j in L[x + 1:]:
                if root(i) != root(j) and km(F[i][3:5], F[j][3:5]) < .3 and alike(F[i][0], F[j][0]):
                    lo, hi = sorted((i, j), key=docs)
                    join(lo, hi, '同じ番地で似た名前')
    # まとめ先の代表：病院らしい名前で、在籍医師の最も多いもの
    G = collections.defaultdict(list)
    for i in range(N):
        G[root(i)].append(i)
    rep = {}
    for L in G.values():
        t = max(L, key=lambda i: (bool(HOSP.search(nz(F[i][0]))) or not any(HOSP.search(nz(F[j][0])) for j in L), docs(i), F[i][8] or 0))
        for i in L:
            rep[i] = t
    fac = sum(1 << q for q, s in enumerate(m['specs']) if s.get('fac'))
    ten = sum(1 << q for q, s in enumerate(m['specs']) if not s.get('extra') and not s.get('fac'))
    audit = [[F[i][2], F[i][0], F[i][1], docs(i), F[rep[i]][0], F[rep[i]][1], docs(rep[i]), round(km(F[i][3:5], F[rep[i]][3:5]), 1), why.get(i, '')] for i in range(N) if rep[i] != i]
    people = lambda: [sum(1 for x in det for d in x[1] if d[2] >> q & 1) for q in range(len(m['specs']))]
    before, same = people(), 0
    for i in range(N):
        t = rep[i]
        if t == i:
            continue
        for d in det[i][1]:  # 同じ医師なら資格を合わせる（同じ学会の名簿に別々に載っていれば別人）
            x = next((x for x in det[t][1] if nz(x[0]) == nz(d[0]) and not x[2] & d[2] & ten), None)
            if x:
                same += 1; x[2] |= d[2]; x[3] |= d[3]
                if x[1] < 0:
                    x[1] = d[1]
            else:
                det[t][1].append(d)
        a, b = F[t], F[i]
        a[5] += [c for c in b[5] if c[0] & fac and not any(y[0] & fac for y in a[5])]
        a[6] = sorted(set(a[6]) | set(b[6])) if set(b[6]) - set(a[6]) else a[6]
        a[7] = sorted(set(a[7]) | set(b[7])); a[8] = max(a[8] or 0, b[8] or 0); a[9] = sorted(set(a[9]) | set(b[9]))
        det[t][0] = det[t][0] or det[i][0]; code[t] = code[t] or code[i]; en[t] = en[t] or en[i]
        if sr['g'][t][0] < 0:
            sr['g'][t] = sr['g'][i]
    recount(m, det)
    # まとめた病院の住所・位置は、医療情報ネットと1km以上違えばそちらに合わせる（移転・住所の誤記）
    moved = []
    for i in {rep[i] for i in range(N) if rep[i] != i} | {i for i in range(N) if (F[i][8] or 0) >= 100}:
        r = F[i]; b = base(r[0]); o = odb.get((r[2], b))
        if o and odn[r[2], b] == 1 and (b.endswith('#') or len(b) >= 6) and km(r[3:5], o[2:4]) > 1:
            if o[1] and 24 < o[2] < 46:
                moved.append([r[0], r[1], o[1], round(km(r[3:5], o[2:4]), 1)])
                r[1] = o[1]; r[3], r[4] = round(o[2], 5), round(o[3], 5)
                pl = max((q for q in PJ if q and q in o[1][3:16]), key=len, default=None)
                sr['g'][i] = [PJ[pl] if pl else -1, '']
    keep = [i for i in range(N) if rep[i] == i and (F[i][5] or not det[i][1])]
    keep = [i for i in keep if F[i][5]]  # 医師も施設情報もない行は落とす
    new = {i: n for n, i in enumerate(keep)}
    at = lambda i: new.get(rep[i])
    m['f'] = [F[i] for i in keep]
    out = {'map.json': m, 'doctors.json': [det[i] for i in keep], 'code.json': [code[i] for i in keep], 'en.json': [en[i] for i in keep]}
    sr['g'] = [sr['g'][i] for i in keep]; out['search.json'] = sr
    rows, seen = [], {}
    for r in ob['v']:
        k = at(r[0])
        if k is None:
            continue
        if k in seen:
            print('お産の情報が重複:', F[r[0]][0]); continue
        seen[k] = 1; rows.append([k] + r[1:])
    ob['v'] = rows; out['obst.json'] = ob
    for p in procs:
        d, seen = load(p), {}
        for r in d['v']:
            k = (at(r[0]), r[1])
            if k[0] is not None and (k not in seen or r[2] > seen[k][2]):
                seen[k] = [k[0]] + r[1:]
        d['v'] = sorted(seen.values(), key=lambda r: (r[0], r[1])); out[p] = d
    for n, o in out.items():
        json.dump(o, open(os.path.join(ROOT, n), 'w', encoding='utf-8'), ensure_ascii=False, separators=(',', ':'))
    print('施設', N, '→', len(keep), ' まとめた施設', len(audit), ' 同一人物として統合', same)
    print('名簿ごとの延べ人数の変化', {m['specs'][q]['k']: a - b for q, (a, b) in enumerate(zip(people_of(out['doctors.json'], m), before)) if a != b})
    if os.environ.get('AUDIT'):
        AUD['merge'] += audit; AUD['named'] += named; AUD['moved'] += moved
        json.dump(AUD, open(os.environ['AUDIT'], 'w'), ensure_ascii=False)
    return len(audit)


AUD = dict(merge=[], named=[], moved=[])


def sorted_f(F, det):
    return sorted(enumerate(F), key=lambda x: -len(det[x[0]][1]))


def people_of(det, m):
    return [sum(1 for x in det for d in x[1] if d[2] >> q & 1) for q in range(len(m['specs']))]


if __name__ == '__main__':
    while main(sys.argv[1]):  # まとめた結果で新たに見つかる組がなくなるまで
        pass
