"""名簿データの点検。データを作り直したあと、公開する前に実行する。

  python3 tools/check_data.py         点検だけ（エラーがあれば終了コード1）
  python3 tools/check_data.py --fix   先に tools/fac_fixes.json の修正をかけ直してから点検

fac_fixes.json: 学会名簿の住所の誤記や、住所から推定した位置の大きなずれの修正。
  from/to … 住所の先頭の置き換え、 ll … 正しい緯度・経度（国土地理院の住所検索で確認）
--fix のあとは split_map.py と build_area.py も実行する。
"""
import collections, json, math, os, re, statistics, sys, unicodedata

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(ROOT, 'tools'))
PREFS = "北海道 青森県 岩手県 宮城県 秋田県 山形県 福島県 茨城県 栃木県 群馬県 埼玉県 千葉県 東京都 神奈川県 新潟県 富山県 石川県 福井県 山梨県 長野県 岐阜県 静岡県 愛知県 三重県 滋賀県 京都府 大阪府 兵庫県 奈良県 和歌山県 鳥取県 島根県 岡山県 広島県 山口県 徳島県 香川県 愛媛県 高知県 福岡県 佐賀県 長崎県 熊本県 大分県 宮崎県 鹿児島県 沖縄県".split()
DUP = re.compile('^(' + '|'.join(PREFS) + r')\s*\1')


def load(n):
    with open(os.path.join(ROOT, n), encoding='utf-8') as fh:
        return json.load(fh)


def nz(s):
    return unicodedata.normalize('NFKC', s or '').replace(' ', '').replace('ヶ', 'ケ').replace('ヵ', 'カ')


def fix(m):
    n = 0
    fixes = collections.defaultdict(list)
    for x in load('tools/fac_fixes.json'):
        fixes[x['n']].append(x)
    for r in m['f']:
        before = (r[1], r[3], r[4])
        r[1] = DUP.sub(r'\1', r[1])
        for x in fixes.get(r[0], []):
            if 'from' in x and r[1].startswith(x['from']):
                r[1] = x['to'] + r[1][len(x['from']):]
            # すでに正しい位置の近く（5km以内）なら触らない
            if 'll' in x and r[1].startswith(x['a']) and km(r[3:5], x['ll']) > 5:
                r[3], r[4] = x['ll']
        n += before != (r[1], r[3], r[4])
    return n


def km(a, b):
    return math.hypot((a[0] - b[0]) * 111, (a[1] - b[1]) * 111 * math.cos(math.radians(a[0])))


def check(m, d):
    err, warn, F = [], [], m['f']
    for n in ('doctors.json', 'addr.json', 'code.json', 'en.json'):
        k = len(load(n))
        if k != len(F):
            err.append(f'{n} の件数 {k} が map.json の {len(F)} と違います')
    mc = load('mapc.json')['f']
    if [r[1] for r in F] != load('addr.json') or [r[4:] for r in F] != [r[4:] for r in mc]:
        err.append('mapc.json / addr.json が古いままです（python3 tools/split_map.py を実行）')
    fac_bits = {1 << i for i, s in enumerate(m['specs']) if s.get('fac')}
    muni = collections.defaultdict(list)
    for c, v in load('tools/area_muni.json').items():
        muni[int(c[:2])].append(nz(v[2]))
    for v in muni.values():
        v.sort(key=len, reverse=True)
    grp = collections.defaultdict(list)
    for i, (r, (_, ppl)) in enumerate(zip(F, d)):
        p = PREFS[r[2] - 1]
        if not r[1].startswith(p):
            err.append(f'住所の都道府県が違います: {r[0]} / {r[1]}（正しくは{p}）')
        if DUP.match(r[1]):
            err.append(f'都道府県名が重複しています: {r[0]} / {r[1]}')
        if not (20 < r[3] < 46 and 122 < r[4] < 154) or (r[3] > 38.5 and r[4] < 138):
            err.append(f'位置が日本の外です: {r[0]} {r[3]},{r[4]}')
        want = collections.Counter((x[2], x[3]) for x in ppl)
        have = collections.Counter()
        for q, s, n in r[5]:
            if q not in fac_bits:
                have[(q, s)] += n
        if want != have:
            err.append(f'人数が医師一覧と合いません: {r[0]}')
        a = nz(r[1])[len(p):]
        k = next((x for x in muni[r[2]] if a.startswith(x)), None)
        if k:
            grp[(r[2], k)].append(i)
    for (_, k), ix in grp.items():
        if len(ix) < 4:
            continue
        mid = [statistics.median(F[i][j] for i in ix) for j in (3, 4)]
        for i in ix:
            x = km(F[i][3:5], mid)
            if x > 40:
                err.append(f'位置が{k}の他の施設から{x:.0f}km離れています: {F[i][0]} / {F[i][1]}')
            elif x > 25:
                warn.append(f'位置の確認をおすすめ（{k}の中心から{x:.0f}km）: {F[i][0]} / {F[i][1]}')
    for i, s in enumerate(m['specs']):
        if s.get('extra') or s.get('fac') or 'mapped' not in s:
            continue
        n = sum(1 for _, ppl in d for x in ppl if x[2] & (1 << i))
        if n != s['mapped']:
            warn.append(f"{s['label']}: 記載は{s['mapped']}名、実際は{n}名（訂正・削除依頼の反映後は差が出ます）")
    with open(os.path.join(ROOT, 'index.html'), encoding='utf-8') as fh:
        vs = dict(re.findall(r"fetch\('(map|mapc|addr|doctors)\.json\?v=(\d+)", fh.read()))
    if len(set(vs.values())) > 1:
        err.append(f'index.html のキャッシュ番号が揃っていません: {vs}')
    return err, warn


def main():
    m, d = load('map.json'), load('doctors.json')
    if '--fix' in sys.argv:
        from listing_requests import bump_cache, dump
        n = fix(m)
        if n:
            dump(os.path.join(ROOT, 'map.json'), m, compact=True)
            bump_cache(ROOT)
        print(f'修正した施設: {n}')
        import runpy
        argv, sys.argv = sys.argv, ['split_map.py', ROOT]
        runpy.run_path(os.path.join(ROOT, 'tools', 'split_map.py'))
        sys.argv = argv
    err, warn = check(m, d)
    for x in warn:
        print('注意  ', x)
    for x in err:
        print('エラー', x)
    print(f'施設 {len(m["f"])}件を点検: エラー {len(err)}件、注意 {len(warn)}件')
    return 1 if err else 0


if __name__ == '__main__':
    sys.exit(main())
