"""外科系の専門医名簿（勤務先が載っているもの）を map.json / doctors.json に取り込む。

  python3 tools/surg_rosters.py <名簿フォルダ> <医療情報ネットCSVフォルダ> [取得日]

名簿フォルダ:
  jsprs.json   日本形成外科学会 専門医一覧（https://jsprs.or.jp/general/specialist/ が読む JSON）
  jcvs_l.html  心臓血管外科専門医認定機構 専門医一覧（https://jcvs.jp/list/list-1/）
  jaes_l.html  日本内分泌外科学会 専門医一覧（https://jaes.umin.jp/nintei/specialist_senmoni_ichiran.html）
  geo.json     座標が空欄の施設の位置（国土地理院 住所検索の結果 {所在地: [緯度, 経度, 見出し]}）
  nou/         日本脳神経外科学会 専門医地図の施設別ページ（あるときだけ取り込む。公開には学会の許可が必要）
医療情報ネットCSV: 病院・診療所の施設票（厚生労働省オープンデータ、PDL1.0）。所在地と座標に使う。

何度実行しても同じ結果になる（自分のビットを消してから入れ直す）。施設は末尾に足すだけで、
並び順で対応している他のファイル（code.json, en.json, search.json, obst.json, proc_*.json）を壊さない。
都道府県と施設名（形成外科は市区町村も）が一致した場合だけ載せ、候補が複数で決められないときは載せない。
実行後: split_map.py → build_area.py → check_data.py
"""
import collections, csv, functools, glob, html, json, math, os, re, sys, unicodedata

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(ROOT, 'tools'))
from check_data import PREFS  # noqa: E402

NEW = [
    dict(k='cvs', label='心臓血管外科専門医', short='心臓血管外科', society='心臓血管外科専門医認定機構', src='心臓血管外科専門医一覧',
         srcUrl='https://jcvs.jp/list/list-1/', listDate='2026年2月', noSido=True, surgical=True),
    dict(k='prs', label='形成外科専門医', short='形成外科', society='日本形成外科学会', src='形成外科学会 専門医一覧',
         srcUrl='https://jsprs.or.jp/general/specialist/', noSido=True, surgical=True),
    dict(k='endo', label='内分泌外科専門医', short='甲状腺外科', society='日本内分泌外科学会', src='専門医・指導医一覧',
         srcUrl='https://jaes.umin.jp/nintei/specialist_senmoni_ichiran.html', surgical=True),
    dict(k='nsurg', label='脳神経外科専門医', short='脳神経外科', society='日本脳神経外科学会', src='脳神経外科学会専門医地図',
         srcUrl='https://www.jnss.or.jp/jns_web/jsp_pub/map.jsp', noSido=True, surgical=True),
]
CORP = re.compile(r'(地方独立行政法人|独立行政法人|国立病院機構|地域医療機能推進機構|労働者健康安全機構|JCHO|国立大学法人|公立大学法人|学校法人|国家公務員共済組合連合会|社会福祉法人|恩賜財団|公益財団法人|公益社団法人|一般財団法人|一般社団法人|財団法人|社団法人|特定医療法人|社会医療法人|医療法人|医療生活協同組合|日本赤十字社|\(医\)|\(社\)|\(財\)|\(医社\)|\(株\))')


# 本院の名前が大学名から決まらないもの・旧名称
ALIAS_RAW = {'東邦大学医学部脳神経外科学講座 (大森)': '東邦大学医療センター大森病院', '東邦大学医学部医学科脳神経外科学講座 (佐倉)': '東邦大学医療センター佐倉病院', '東京大学医科学研究所脳腫瘍外科': '東京大学医科学研究所附属病院',
             '日本大学医学部': '日本大学医学部附属板橋病院', '東邦大学医学部': '東邦大学医療センター大森病院', '東京大学': '東京大学医学部附属病院', '東京大学医学部': '東京大学医学部附属病院',
             '獨協医科大学越谷病院': '獨協医科大学埼玉医療センター', '防衛医科大学校': '防衛医科大学校病院', '東京女子医科大学東医療センター': '東京女子医科大学附属足立医療センター',
             '草津総合病院': '淡海医療センター', '昭和大学病院': '昭和医科大学病院', '昭和大学横浜市北部病院': '昭和医科大学横浜市北部病院', '昭和大学藤が丘病院': '昭和医科大学藤が丘病院',
             '昭和大学': '昭和医科大学病院', '昭和大学医学部': '昭和医科大学病院', '昭和大学江東豊洲病院': '昭和医科大学江東豊洲病院', '東京医科歯科大学': '東京科学大学病院', '東京医科歯科大学病院': '東京科学大学病院',
             '東京医科歯科大学大学院': '東京科学大学病院', '関西ろうさい病院': '関西労災病院', '大阪府立急性期・総合医療センター': '大阪急性期・総合医療センター', '総合病院長岡赤十字病院': '長岡赤十字病院',
             '横浜市立大附属市民総合医療センター': '横浜市立大学附属市民総合医療センター', '北野病院': '医学研究所北野病院', '湘南藤沢総合病院': '湘南藤沢徳洲会病院', '長崎みなとメディカルセンター市民病院': '長崎みなとメディカルセンター',
             '財団法人平成紫川会社会保険小倉記念病院': '小倉記念病院', '日立製作所日立総合病院': '日立総合病院', '筑波大学医学医療系': '筑波大学附属病院', '筑波大学附属病': '筑波大学附属病院', '自治医科大学': '自治医科大学附属病院',
             'NHO高知病院': '国立病院機構高知病院', '沖縄県立南部医療センター・こども医療センター': '沖縄県立南部医療センター・こども医療センター'}


@functools.lru_cache(maxsize=None)
def nz(s):
    s = re.sub(r'\s+', '', unicodedata.normalize('NFKC', s or '')).lower()
    for a, b in (('ヶ', 'ケ'), ('ヵ', 'カ'), ('髙', '高'), ('﨑', '崎'), ('澤', '沢'), ('齋', '斎'), ('齊', '斉'), ('邊', '辺'), ('邉', '辺'), ('濵', '浜'), ('濱', '浜'), ('廣', '広'), ('國', '国'), ('櫻', '桜'), ('獨', '独')):
        s = s.replace(a, b)
    s = s.replace('付属', '附属').replace('皮膚', '皮フ').replace('皮ふ', '皮フ').replace('医大', '医科大学')
    return re.sub(r'[・･,、.。\-‐－―~〜/／「」『』&＆]', '', s)


def keys(raw):
    """施設名の照合キー。確かなものから順に返す"""
    s = unicodedata.normalize('NFKC', raw or '')
    out = [nz(s)]
    # 「医療法人社団 ○○会 △△病院」→「△△病院」（空白で区切られた最後の部分）
    parts = [p for p in re.split(r'\s+', s.strip()) if p]
    for p in parts[::-1]:
        if len(parts) > 1 and re.search(r'(病院|クリニック|医院|診療所|センター|外科|皮膚科)$', p) and not GENERIC.match(nz(p)):
            out.append(nz(p)); break
    c = CORP.sub('', s.replace(' ', ''))
    c = re.sub(r'^(社団|財団)', '', c)
    out.append(nz(c))
    m = re.match(r'^[^ ]{1,14}?会(?=.{2,}(病院|クリニック|医院|診療所|センター)$)', c)
    if m:
        out.append(nz(c[m.end():]))
    # 大学の講座・診療科名は、その大学の本院とみなす
    m = re.match(r'^(.+?大学)(?:$|大学院|医学部|医学系|病院|附属病院|付属病院|医学研究|心臓|血管|形成|外科|乳腺|第|脳|神経|救急|リハ)', nz(s))
    if m and not re.search(r'(センター|分院|(?<!附属)(?<!付属)(?<!大学)(?<!医学部)病院)', nz(s)[m.end(1):]):
        u = m.group(1)
        out += [u + x for x in ('病院', '医学部附属病院', '医学部付属病院', '附属病院', '付属病院', '')]
    # 末尾の診療科・部署名を外す
    d = re.sub(r'(病院|医療センター|クリニック)(心臓血管|血管|形成|胸部|外科|乳腺|内分泌|耳鼻|頭頸部|頭頚部|泌尿器|美容|脳|脊髄|脊椎|神経|救急|総合診療|リハ|内科|放射線|健診).*$', r'\1', nz(c))
    out.append(d)
    out.append(nz(re.sub(r'(センター)病院$', r'\1', d) if d.endswith('センター病院') else re.sub(r'センター$', 'センター病院', d)))
    if nz(s) in ALIAS:
        out.insert(0, nz(ALIAS[nz(s)]))
    if nz(s).startswith('都立'):
        out.append('東京' + nz(s))
    return [k for i, k in enumerate(out) if len(k) >= 3 and k not in out[:i]]


# 名前の一部だけを取り出したとき、それだけでは施設を特定できないもの
GENERIC = re.compile(r'^.{0,3}(美容|形成|スキン|皮フ科?|整形|心臓血管|血管|中央|総合|外科|形成美容|美容形成)*(外科|皮フ科|クリニック|病院|医院|センター|診療所)$|^.{1,4}院$')
ALIAS = {nz(k): v for k, v in ALIAS_RAW.items()}


def pname(s):
    return nz(s)


def nfkc(s):
    """全角の英数字・空白を半角にそろえる（表示用）"""
    return re.sub(r'\s+', ' ', unicodedata.normalize('NFKC', s or '')).strip()


def km(a, b):
    return math.hypot((a[0] - b[0]) * 111, (a[1] - b[1]) * 111 * math.cos(math.radians(a[0])))


def nou(d):
    """脳神経外科：施設番号ごとのページ → (都道府県, 住所, 施設名, 氏名, False)"""
    ken = {int(k): PREFS.index(v) + 1 for k, v in json.load(open(os.path.join(d, 'ken.json'), encoding='utf-8')).items()}  # 学会サイト独自の県番号
    out = []
    for p, i, n in json.load(open(os.path.join(d, 'list.json'), encoding='utf-8')):
        f = os.path.join(d, i + '.html')
        if not os.path.exists(f):
            continue
        p = ken[p]
        t = re.sub(r'(?s)<(script|style).*?</\1>', '', open(f, encoding='utf-8').read())
        c = [[re.sub(r'\s+', ' ', html.unescape(re.sub('<[^>]+>', '', x))).strip() for x in re.findall(r'(?s)<t[dh][^>]*>(.*?)</t[dh]>', r)] for r in re.findall(r'(?s)<tr[^>]*>(.*?)</tr>', t)]
        adr = next((x[1] for x in c if len(x) > 1 and x[0] == '住所'), '')
        h = next((q for q, x in enumerate(c) if x and x[0] == '氏名'), None)
        for x in c[h + 1:] if h is not None else []:
            if x and x[0] and len(x) <= 3:
                out.append((p, adr, n, x[0], False))
    return out


def rosters(d):
    """→ {spec: [(都道府県番号, 市区町村 or '', 施設名, 氏名, 指導医か)]}"""
    rd = lambda n: open(os.path.join(d, n), encoding='utf-8').read()
    P = {p: i + 1 for i, p in enumerate(PREFS)}
    P.update({re.sub('[都府県]$', '', p): i for p, i in list(P.items()) if p != '北海道'})
    txt = lambda c: html.unescape(re.sub(r'<[^>]+>', '', c)).strip()
    trs = lambda t: [re.findall(r'<td[^>]*>(.*?)</td>', r, re.S) for r in re.findall(r'<tr[^>]*>(.*?)</tr>', t, re.S)]
    out = {'prs': [], 'cvs': [], 'endo': []}
    if os.path.exists(os.path.join(d, 'nou', 'list.json')):
        out['nsurg'] = nou(os.path.join(d, 'nou'))
    for x in json.loads(rd('jsprs.json')):
        o, c = (x['nameOffice'] or '').strip(), x['shikuchosonOffice'] or ''
        out['prs'].append((P.get(x['todofukenOffice'], 0), '' if c == 'なし' else c, '' if re.search('退職|^なし$', o) else o, x['name'], False))
    for r in trs(rd('jcvs_l.html')):
        if len(r) == 4 and txt(r[0]) != '所属都道府県' and txt(r[2]):
            out['cvs'].append((P.get(txt(r[0]), 0), '', txt(r[3]), txt(r[2]), False))
    t = rd('jaes_l.html')
    heads = [(m.start(), txt(m.group(1))) for m in re.finditer(r'<h[2-5][^>]*>(.*?)</h[2-5]>', t, re.S)]
    for i, (pos, h) in enumerate(heads):
        for r in trs(t[pos:heads[i + 1][0] if i + 1 < len(heads) else len(t)]):
            if len(r) == 4 and 'iro1' in r[0]:  # 専門医（名誉・暫定・登録認定医は除く）
                out['endo'].append((P.get(h, 0), '', txt(r[2]), txt(r[1]), '指導医' in r[0]))
    return out


def recount(m, det):
    """資格の組合せごとの人数（地図・一覧の件数のもと）を doctors.json から作り直す。産科の施設の印は残す"""
    fac = sum(1 << q for q, s in enumerate(m['specs']) if s.get('fac'))
    for r, x in zip(m['f'], det):
        c = collections.Counter((d[2], d[3]) for d in x[1])
        r[5] = [y for y in r[5] if y[0] & fac] + [[a, d, n] for (a, d), n in c.items()]


def main(src, od, asof):
    load = lambda n: json.load(open(os.path.join(ROOT, n), encoding='utf-8'))
    m, det, code, en, sr = (load(n) for n in ('map.json', 'doctors.json', 'code.json', 'en.json', 'search.json'))
    F = m['f']
    for s in NEW:
        i = next((i for i, x in enumerate(m['specs']) if x['k'] == s['k']), None)
        if i is None:
            m['specs'].append({}); i = len(m['specs']) - 1
        m['specs'][i] = dict(s, asof=asof); s['bit'] = 1 << i
    cities, memo = sorted({nz(n) for n in sr['placesJa'] if n}, key=len, reverse=True), {}
    clear = ~sum(s['bit'] for s in NEW)
    for r in det:
        r[1] = [d for d in ([x[0], x[1], x[2] & clear, x[3] & clear] for x in r[1]) if d[2]]
    # 照合表：既存の施設（在籍医師の多い順）
    idx = collections.defaultdict(list)
    for i, r in enumerate(F):
        for k in keys(r[0])[:3]:
            if i not in idx[r[2], k]:
                idx[r[2], k].append(i)
    gp = os.path.join(src, 'geo.json')
    geo = json.load(open(gp, encoding='utf-8')) if os.path.exists(gp) else {}
    oidx, OD, by_pref = collections.defaultdict(list), [], collections.defaultdict(list)
    for f in sorted(glob.glob(os.path.join(od, '**', '*facility_info*.csv'), recursive=True)):
        beds = None
        for x in csv.DictReader(open(f, encoding='utf-8-sig')):
            try:
                la, ln = float(x['所在地座標（緯度）']), float(x['所在地座標（経度）'])
            except ValueError:
                la = ln = 0
            if la < 1 and x['所在地'] in geo:  # 座標が空欄の施設は、国土地理院の住所検索で補ったものを使う
                la, ln = geo[x['所在地']][:2]
            if not (24 < la < 46 and 122 < ln < 146):
                continue
            beds = beds or [c for c in x if '床' in c and '合計' in c]
            p = int(x['都道府県コード'])
            j = len(OD); OD.append((nfkc(x['正式名称']), nfkc(x['所在地']), p, la, ln, x['案内用ホームページアドレス'].strip(), beds and x[beds[0]], nz(x['正式名称']))); by_pref[p].append(j)
            ks = keys(x['正式名称'])[:3] + ([nz(x['略称'])] if len(nz(x['略称'])) >= 4 else [])
            for k in set(ks):
                oidx[p, k].append(j)
    PJ = {n: i for i, n in enumerate(sr['placesJa'])}
    new_of, in_city = {}, {}
    addr_ok = lambda a, city: not city or nz(city) in nz(a)

    def add_od(j):
        """医療情報ネットの施設 → 既存施設の番号（同名で300m以内なら同じ施設）、なければ末尾に追加"""
        if j in new_of:
            return new_of[j]
        n, a, p, la, ln, url, bd = OD[j][:7]
        ks = set(keys(n)[:3])
        near = [i for k in ks for i in idx[p, k] if km((la, ln), F[i][3:5]) < .3]
        if near:
            new_of[j] = max(near, key=lambda i: len(det[i][1])); return new_of[j]
        a2 = a if a.startswith(PREFS[p - 1]) else PREFS[p - 1] + a
        pl = max((q for q in PJ if q and a2[len(PREFS[p - 1]):].startswith(q)), key=len, default=None)
        i = new_of[j] = len(F)
        F.append([n, a2, p, round(la, 5), round(ln, 5), [], [], [], int(bd) if str(bd or '').isdigit() else 0, []])
        det.append([url if url.startswith('http') else '', []]); code.append(''); en.append('')
        sr['g'].append([PJ[pl] if pl else -1, ''])
        for k in ks:
            idx[p, k].append(i)
        return i

    def find(p, city, name):
        ks = keys(name)
        u = [k for k in ks if re.search(r'大学(病院|医学部附属病院|附属病院)$', k)]
        if u:  # 大学の本院：表記ゆれで重複登録されているときは、在籍医師の最も多いもの
            c = [i for k in u for i in idx[p, k] if nz(F[i][0]) == k and addr_ok(F[i][1], city)]
            if c:
                return max(c, key=lambda i: len(det[i][1]))
        for k in ks:
            c = [i for i in idx[p, k] if addr_ok(F[i][1], city)]
            ex = [i for i in c if nz(F[i][0]) == k]  # 名前がそのまま同じものを優先
            c = ex or c
            if len(c) > 1:  # 病院の重複登録は、在籍医師が圧倒的に多い本体に寄せる
                c.sort(key=lambda i: -len(det[i][1]))
                same = all(nz(F[i][0]) == nz(F[c[0]][0]) for i in c)
                if (F[c[0]][8] or 0) >= 100 and len(det[c[0]][1]) >= (1 if same else 5) * max(1, len(det[c[1]][1])):
                    return c[0]
            if len(c) > 1:  # 同じ建物の重複登録は、在籍医師の最も多いものに寄せる
                c.sort(key=lambda i: -len(det[i][1]))
                if all(km(F[c[0]][3:5], F[i][3:5]) < 6 and nz(F[i][0]) == nz(F[c[0]][0]) and (city or '病院' in name or 'センター' in name) for i in c[1:]):
                    c = c[:1]
            o = [j for j in oidx[p, k] if addr_ok(OD[j][1], city)]
            if len(c) == 1:
                # 医療情報ネットに離れた同名施設があるときは決められない
                if all(km(F[c[0]][3:5], OD[j][3:5]) < 6 for j in o) or city or (F[c[0]][8] or 0) >= 100:
                    return c[0]
                return None
            if not c and len(o) == 1:
                return add_od(o[0])
            if (c or o) and '大学' not in k:
                return None
        # 市区町村が分かるときだけ、名前の一部一致（1施設に決まる場合のみ）
        core = min((k for k in keys(name) if len(k) >= 5), key=len, default='')
        if city and core:
            if (p, city) not in in_city:
                in_city[p, city] = [j for j in by_pref[p] if nz(city) in nz(OD[j][1])]
            full = nz(name)
            o = [j for j in in_city[p, city] if (core in OD[j][7] or (len(OD[j][7]) >= 6 and not OD[j][7].isascii() and not re.match('[a-z]', OD[j][7]) and OD[j][7] in full))]
            if len(o) == 1 and not ('病院' in name and '病院' not in re.sub('病院サテライト', '', OD[o[0]][0])):
                return add_od(o[0])
        return None

    def by_addr(p, adr, name):
        """番地まで一致し、名前も似ている施設"""
        from merge_facs import alike, num_sig
        if not sig:
            for i, r in enumerate(F[:n0]):
                sig[r[2], num_sig(r[1])].append((0, i))
            for j, o in enumerate(OD):
                sig[o[2], num_sig(o[1])].append((1, j))
        q = num_sig(adr)
        nm = re.sub('(.{4,})(脳神経外科|脳外科|神経内科)$', r'\1', nfkc(name))
        head = nz(adr)[:3]
        for want in (0, 1):
            L = [x for t, x in sig.get((p, q), []) if t == want and len(q) >= 2 and head in nz((F if want == 0 else OD)[x][1]) and alike((F if want == 0 else OD)[x][0], nm)]
            if L:
                return max(L, key=lambda i: len(det[i][1])) if want == 0 else add_od(L[0])

    sig, n0 = collections.defaultdict(list), len(F)
    R, miss, audit = rosters(src), {}, collections.Counter()
    for s in [s for s in NEW if s['k'] in R]:
        k, b, st, ms, seen = s['k'], s['bit'], collections.Counter(), collections.Counter(), set()
        for p, city, off, name, sido in R[k]:
            st['total'] += 1
            if not off or not p:
                st['nofac'] += 1; continue
            if k == 'nsurg':  # 住所が分かる：市区町村で絞り、だめなら番地で探す
                adr, city = city, next((q for q in cities if nz(city).startswith(q)), '')
                q = (p, adr, off)
                if q not in memo:
                    memo[q] = find(p, city, off)
                    if memo[q] is None:
                        memo[q] = by_addr(p, adr, off)
                    if memo[q] is None and off.endswith('脳神経外科'):
                        memo[q] = find(p, city, off[:-5])
                i = memo[q]
            else:
                i = find(p, city, off)
            if i is None:
                st['nogeo'] += 1; ms[PREFS[p - 1] + ' ' + city + ' ' + off] += 1; continue
            st['mapped'] += 1
            if nz(off) != nz(F[i][0]):
                audit[k, PREFS[p - 1], city, off, F[i][0], F[i][1]] += 1
            d = next((x for x in det[i][1] if pname(x[0]) == pname(name) and not x[2] & b), None)
            if not d:
                d = [name.replace('\u3000', ' '), -1, 0, 0]; det[i][1].append(d)
            d[2] |= b
            if sido:
                d[3] |= b
        sp = next(x for x in m['specs'] if x['k'] == k)
        sp.update({x: st[x] for x in ('total', 'nofac', 'nogeo', 'mapped')}); miss[k] = ms
        print(k, dict(st), f"{st['mapped'] / st['total']:.1%}")
    recount(m, det)
    dump = lambda o, n: json.dump(o, open(os.path.join(ROOT, n), 'w', encoding='utf-8'), ensure_ascii=False, separators=(',', ':'))
    for o, n in ((m, 'map.json'), (det, 'doctors.json'), (code, 'code.json'), (en, 'en.json'), (sr, 'search.json')):
        dump(o, n)
    print('施設', len(F), '追加', sum(1 for i in set(new_of.values()) if i >= len(F) - len(new_of)))
    if os.environ.get('AUDIT'):  # 名前がそのまま一致しなかった組（目視確認用）
        json.dump([list(k) + [n] for k, n in audit.items()], open(os.environ['AUDIT'], 'w'), ensure_ascii=False)
    return miss


if __name__ == '__main__':
    miss = main(sys.argv[1], sys.argv[2], sys.argv[3] if len(sys.argv) > 3 else '')
    for k, c in miss.items():
        print(k, '照合できなかった勤務先', c.most_common(int(os.environ.get('N', 12))))
