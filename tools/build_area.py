"""地域別ページ（検索エンジン向けの静的ページ）と sitemap.xml を作る。

map.json / doctors.json から、都道府県・市区町村ごと × 専門医の種類ごとの一覧ページを area/ 以下に書き出す。
医師の氏名は載せず、医療機関ごとの専門医の人数だけを載せる（氏名は地図ページで表示）。
使い方: python3 tools/build_area.py   （リポジトリのルートで。データを作り直したり訂正・削除を反映したあとに毎回）
"""
import json, os, re, shutil, unicodedata, datetime, collections, html, math

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
BASE = 'https://napochan26.github.io/rheuma-map/'
SITE = '全国専門医アトラス'
MAIL = 'garapiko314@gmail.com'
OUT = os.path.join(ROOT, 'area')

M = json.load(open(os.path.join(ROOT, 'map.json'), encoding='utf-8'))
DOCS = json.load(open(os.path.join(ROOT, 'doctors.json'), encoding='utf-8'))
MUNI = json.load(open(os.path.join(ROOT, 'tools', 'area_muni.json'), encoding='utf-8'))
JST = datetime.timezone(datetime.timedelta(hours=9))
NOW = datetime.datetime.now(JST)
TODAY = NOW.strftime('%Y-%m-%d')
TODAY_JA = f'{NOW.year}年{NOW.month}月{NOW.day}日'

PREFS = "北海道 青森県 岩手県 宮城県 秋田県 山形県 福島県 茨城県 栃木県 群馬県 埼玉県 千葉県 東京都 神奈川県 新潟県 富山県 石川県 福井県 山梨県 長野県 岐阜県 静岡県 愛知県 三重県 滋賀県 京都府 大阪府 兵庫県 奈良県 和歌山県 鳥取県 島根県 岡山県 広島県 山口県 徳島県 香川県 愛媛県 高知県 福岡県 佐賀県 長崎県 熊本県 大分県 宮崎県 鹿児島県 沖縄県".split()
REGIONS = [('北海道・東北', 1, 7), ('関東', 8, 14), ('中部', 15, 23), ('近畿', 24, 30), ('中国', 31, 35), ('四国', 36, 39), ('九州・沖縄', 40, 47)]
COLOR = {'rheum': '#0B6A73', 'resp': '#C8502A', 'diab': '#A8326E', 'neuro': '#2D7D46', 'cardio': '#B3122E', 'seikei': '#86592D', 'hem': '#8A3FA0', 'liver': '#A8660C', 'cvs': '#8E2F45', 'prs': '#3B6FB6', 'endo': '#1E7F72', 'nsurg': '#4B4FA6'}
SCHEMA_SPEC = {'rheum': 'Rheumatologic', 'resp': 'Pulmonary', 'diab': 'Endocrine', 'neuro': 'Neurologic', 'cardio': 'Cardiovascular', 'seikei': 'Musculoskeletal', 'hem': 'Hematologic', 'liver': 'Gastroenterologic', 'cvs': 'Surgical', 'prs': 'PlasticSurgery', 'endo': 'Surgical', 'nsurg': 'Neurologic'}
SPECS = [dict(s, bit=1 << i) for i, s in enumerate(M['specs']) if not s.get('extra') and not s.get('fac')]  # fac tabs (産科) are facilities, not doctors: no area pages
CERTS, FUNCS = M['certs'], M['funcs']

def E(s): return html.escape(str(s), quote=True)
def nz(s): return unicodedata.normalize('NFKC', s or '').replace(' ', '').replace('　', '').replace('ヶ', 'ケ').replace('ヵ', 'カ').replace('之', 'ノ')
def slug(r): return re.sub(r'[^a-z0-9]+', '-', r.lower()).strip('-')
def num(n): return f'{n:,}'

# ---- 市区町村 ----
PSLUG = {}
CANDS = collections.defaultdict(list)       # pref -> [(code, 照合名)]
MN = {}                                     # code -> dict(name, full, slug, parent)
for c, (pj, pr, mj, mr) in MUNI.items():
    p = int(c[:2]); PSLUG[p] = slug(re.sub(r'\s+(KEN|FU|TO)$', '', pr))
    name, rs = mj, mr
    g = re.match(r'^(.+?郡)(.+)$', mj)
    if g:
        name = g.group(2); rs = re.sub(r'^.*?\bGUN\s+', '', mr)
        CANDS[p].append((c, g.group(2)))
    CANDS[p].append((c, mj))
    MN[c] = dict(name=name, full=mj, slug=slug(rs), parent=None, p=p)
    g = re.match(r'^(.+?市)(.+区)$', mj)
    if g:  # 政令指定都市の区 → 市全体のページも作る
        cc = 'C' + c[:2] + g.group(1)
        if cc not in MN:
            MN[cc] = dict(name=g.group(1), full=g.group(1), slug=slug(re.sub(r'\s+\S+\s+KU$', '', mr)), parent=None, p=p, city=True, ord=f'{int(c) // 10 * 10:05d}')
            CANDS[p].append((cc, g.group(1)))
        MN[c]['parent'] = cc; MN[c]['short'] = g.group(2)
for v in CANDS.values(): v.sort(key=lambda x: -len(nz(x[1])))
seen = collections.defaultdict(set)         # 同じ県で同じスラッグにならないように
for c in sorted(MN):
    m = MN[c]; k = m['p']
    if m['slug'] in seen[k] or not m['slug']: m['slug'] = (m['slug'] + '-' if m['slug'] else 'm') + re.sub(r'\D', '', c)[-5:]
    seen[k].add(m['slug'])

def muni_of(addr, p):
    a = nz(addr)
    for _ in range(2): a = re.sub(r'^(北海道|東京都|京都府|大阪府|.{2,3}県)', '', a)
    for c, n in CANDS.get(p, []):
        if a.startswith(nz(n)): return c
    return None

# ---- 医療機関 ----
FAC = []
miss = 0
for i, r in enumerate(M['f']):
    url, ppl = DOCS[i]
    cnt = {s['k']: sum(1 for x in ppl if x[2] & s['bit']) for s in SPECS}
    sd = {s['k']: sum(1 for x in ppl if x[3] & s['bit']) for s in SPECS}
    if not any(cnt.values()): continue
    c = muni_of(r[1], r[2])
    if not c: miss += 1
    FAC.append(dict(i=i, n=r[0], a=r[1], p=r[2], lat=r[3], lng=r[4], cnt=cnt, sd=sd, ct=r[7] or [], bd=r[8] or 0, fn=r[9] or [], u=url or '', m=c))

# 住所から判別できないとき（旧市町村名・表記ゆれ）は、同じ都道府県で最も近い医療機関の市区町村にする
for f in FAC:
    if f['m']: continue
    best = min((g for g in FAC if g['m'] and g['p'] == f['p']), key=lambda g: (g['lat'] - f['lat']) ** 2 + (g['lng'] - f['lng']) ** 2, default=None)
    if best and ((best['lat'] - f['lat']) ** 2 + (best['lng'] - f['lng']) ** 2) ** .5 < .03: f['m'] = best['m']; miss -= 1

def in_area(f, code):
    return f['m'] == code or (f['m'] and MN[f['m']]['parent'] == code)

# ---- HTML ----
CSS = """:root{--paper:#F3F5F4;--surface:#fff;--ink:#16252D;--muted:#5B6B72;--line:#DCE3E2;--accent:#0B6A73;--soft:#E2F0EF;--c:var(--accent);color-scheme:light dark}
@media (prefers-color-scheme:dark){:root{--paper:#0F171B;--surface:#152128;--ink:#E4ECEC;--muted:#93A4A9;--line:#24343B;--accent:#4FB8BF;--soft:#163A3E}}
*{box-sizing:border-box}html{-webkit-text-size-adjust:100%}body{margin:0;background:var(--paper);color:var(--ink);font:15px/1.75 "Zen Maru Gothic","Hiragino Maru Gothic ProN","Hiragino Sans","Hiragino Kaku Gothic ProN","Yu Gothic UI",Meiryo,system-ui,sans-serif}
a{color:var(--accent)}.top{background:var(--surface);border-bottom:1px solid var(--line)}.top div{max-width:960px;margin:0 auto;padding:10px 18px;display:flex;align-items:center;gap:12px;justify-content:space-between}
.brand{display:inline-flex;align-items:center;gap:10px;font-weight:700;font-size:14px;color:var(--ink);text-decoration:none}.btn{display:inline-flex;align-items:center;gap:6px;padding:7px 14px;border-radius:999px;background:var(--accent);color:#fff;text-decoration:none;font-weight:700;font-size:14px;white-space:nowrap}
@media (prefers-color-scheme:dark){.btn{color:#06262A}}.btn.o{background:transparent;color:var(--accent);border:1px solid var(--line)}
main{max-width:960px;margin:0 auto;padding:14px 18px 40px}.bc{font-size:13px;color:var(--muted);margin:2px 0 10px}.bc a{color:var(--muted)}.bc ol{list-style:none;padding:0;margin:0;display:flex;flex-wrap:wrap;gap:4px}.bc li:not(:last-child)::after{content:"›";margin-left:4px}
h1{font-size:clamp(21px,4.4vw,28px);line-height:1.4;margin:6px 0 8px;border-left:6px solid var(--c);padding-left:12px}h2{font-size:19px;margin:28px 0 10px}h3{font-size:16.5px;margin:0 0 2px;line-height:1.5}
.lead{color:var(--muted);margin:0 0 14px}.chips{display:flex;flex-wrap:wrap;gap:8px;margin:12px 0}.chip{padding:5px 12px;border-radius:999px;border:1px solid var(--line);background:var(--surface);text-decoration:none;color:var(--ink);font-size:14px}.chip[aria-current]{background:var(--c);border-color:var(--c);color:#fff}.chip b{font-weight:700}
.stats{display:flex;flex-wrap:wrap;gap:10px;margin:14px 0}.stat{background:var(--surface);border:1px solid var(--line);border-radius:12px;padding:10px 16px;min-width:130px}.stat b{display:block;font-size:22px;color:var(--c)}.stat span{font-size:13px;color:var(--muted)}
.cards{list-style:none;padding:0;margin:0;display:grid;gap:10px}.card{background:var(--surface);border:1px solid var(--line);border-radius:12px;padding:12px 16px;border-left:4px solid var(--c)}
.ad{font-size:13.5px;color:var(--muted);margin:0 0 6px}.ct{font-size:14.5px;margin:0 0 6px}.ct b{color:var(--c);font-size:16px}.tags{display:flex;flex-wrap:wrap;gap:5px;margin:0 0 8px}.tag{font-size:12px;padding:1px 8px;border-radius:6px;background:var(--soft);color:var(--ink)}.tag.g{background:#F6EBCF;color:#5A4410}
.ln{display:flex;flex-wrap:wrap;gap:8px 14px;font-size:14px}.grid{display:grid;grid-template-columns:repeat(auto-fill,minmax(190px,1fr));gap:8px;list-style:none;padding:0;margin:0}.grid a{display:flex;justify-content:space-between;gap:8px;background:var(--surface);border:1px solid var(--line);border-radius:10px;padding:8px 12px;text-decoration:none;color:var(--ink)}.grid a span{color:var(--muted);font-size:13px;white-space:nowrap}
table{width:100%;border-collapse:collapse;background:var(--surface);border:1px solid var(--line);border-radius:12px;overflow:hidden;font-size:14px}th,td{padding:7px 10px;border-bottom:1px solid var(--line);text-align:left}td.n,th.n{text-align:right;white-space:nowrap}.tw{overflow-x:auto}
.note{font-size:13px;color:var(--muted);background:var(--surface);border:1px solid var(--line);border-radius:12px;padding:12px 16px;margin-top:26px}footer{max-width:960px;margin:0 auto;padding:0 18px 40px;font-size:12.5px;color:var(--muted)}footer a{color:var(--muted)}
.grid.big{grid-template-columns:repeat(auto-fill,minmax(250px,1fr))}.grid.big a{flex-direction:column;gap:2px;padding:12px 16px;font-weight:700;font-size:16px}
.reg{margin:18px 0 6px;font-size:15px;color:var(--muted)}"""

CUR = ' aria-current="page"'

def page(path, title, desc, h1, body, crumbs, color=None, ld=None):
    """path: area/ からの相対ディレクトリ（'' = area/）。crumbs: [(name, dir or None)]"""
    depth = path.count('/') + 2 if path else 1
    up = '../' * depth                                      # → サイトのルート
    canon = BASE + 'area/' + (path + '/' if path else '')
    items = [(SITE, BASE)] + [(n, BASE + 'area/' + (d + '/' if d else '')) for n, d in crumbs]
    bl = {'@context': 'https://schema.org', '@type': 'BreadcrumbList', 'itemListElement': [{'@type': 'ListItem', 'position': k + 1, 'name': n, 'item': u} for k, (n, u) in enumerate(items)]}
    lds = [bl] + ([ld] if ld else [])
    def rel(u): return up + u[len(BASE):] if u.startswith(BASE) else u
    bc = '<nav class="bc" aria-label="パンくずリスト"><ol>' + ''.join(
        '<li>' + (E(n) if k == len(items) - 1 else f'<a href="{E(rel(u))}">{E(n)}</a>') + '</li>' for k, (n, u) in enumerate(items)) + '</ol></nav>'
    srcs = '、'.join(f'{E(s["society"])}「<a href="{E(s["srcUrl"])}" rel="nofollow noopener" target="_blank">{E(s["src"])}</a>」（{E(s["asof"])}取得）' for s in SPECS)
    h = f"""<!doctype html>
<html lang="ja">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width,initial-scale=1">
<title>{E(title)}</title>
<meta name="description" content="{E(desc)}">
<link rel="icon" href="{up}favicon.svg" type="image/svg+xml">
<link rel="canonical" href="{E(canon)}">
<meta property="og:type" content="website"><meta property="og:site_name" content="{SITE}"><meta property="og:title" content="{E(title)}"><meta property="og:description" content="{E(desc)}"><meta property="og:url" content="{E(canon)}"><meta name="twitter:card" content="summary">
<link rel="preconnect" href="https://fonts.googleapis.com"><link rel="preconnect" href="https://fonts.gstatic.com" crossorigin>
<link rel="stylesheet" href="https://fonts.googleapis.com/css2?family=Zen+Maru+Gothic:wght@500;700&display=swap" media="print" onload="this.media='all'">
<style>{CSS}</style>
{''.join(f'<script type="application/ld+json">{json.dumps(x, ensure_ascii=False, separators=(",", ":"))}</script>' for x in lds)}
</head>
<body{f' style="--c:{color}"' if color else ''}>
<header class="top"><div><a class="brand" href="{up}"><img src="{up}atlas.svg" alt="" width="87" height="26">{SITE}</a><a class="btn" href="{up}">地図で探す</a></div></header>
<main>
{bc}
<h1>{E(h1)}</h1>
{body}
<div class="note">掲載内容は各学会が公開している専門医名簿（{srcs}）をもとに作成しています。学会名簿では、複数の施設に勤務する医師は1施設のみ掲載されています。診療日や担当医は変わることがあるため、受診の前に必ず医療機関へご確認ください。このページでは医師の氏名は表示していません。氏名は<a href="{up}">地図</a>で医療機関を選ぶと表示されます。掲載の停止・訂正のご依頼は {E(MAIL)} までご連絡ください。</div>
</main>
<footer><a href="{up}area/">地域から探す</a> ・ <a href="{up}">地図で探す</a> ・ © {SITE}（非営利の情報サイト）</footer>
</body>
</html>
"""
    d = os.path.join(OUT, path)
    os.makedirs(d, exist_ok=True)
    open(os.path.join(d, 'index.html'), 'w', encoding='utf-8').write(h)
    PAGES.append((canon, OLDMOD.get(canon) if OLD.get(path) == h else TODAY))

def certs_of(f, spec=None):
    return [CERTS[c]['label'] for c in f['ct'] if c < len(CERTS) and (spec is None or CERTS[c]['spec'] == spec)]

def card(f, s, up):
    k = s['k']; c = f['cnt'][k]
    line = f'<b>{c}</b>名' + (f'（うち指導医 {f["sd"][k]}名）' if f['sd'][k] and not s.get('noSido') else '')
    others = [f'{o["short"]} {f["cnt"][o["k"]]}名' for o in SPECS if o['k'] != k and f['cnt'][o['k']]]
    tags = ''.join(f'<span class="tag g">{E(t)}</span>' for t in certs_of(f, k)) + ''.join(f'<span class="tag">{E(FUNCS[x]["label"])}</span>' for x in f['fn'] if x < len(FUNCS)) + (f'<span class="tag">病床 {num(f["bd"])}床</span>' if f['bd'] else '')
    from urllib.parse import quote
    gq = E(quote(f['n'] + ' ' + re.sub(r'\s', '', f['a'])))
    return f"""<li class="card"><h3>{E(f['n'])}</h3><p class="ad">{E(f['a'])}</p><p class="ct">{E(s['label'])} {line}{'　ほか ' + E('・'.join(others)) if others else ''}</p>{f'<div class="tags">{tags}</div>' if tags else ''}<div class="ln"><a href="{up}?at={f['lat']},{f['lng']}#{k}">地図で見る・医師名</a><a href="https://www.google.com/maps/search/?api=1&amp;query={gq}" rel="nofollow noopener" target="_blank">Google マップ</a>{f'<a href="{E(f["u"])}" rel="nofollow noopener" target="_blank">施設のサイト</a>' if f['u'] else ''}</div></li>"""

def org_ld(fs, s, name):
    els = []
    for k, f in enumerate(fs[:100]):
        t = 'Hospital' if (f['bd'] or '病院' in f['n']) else 'MedicalClinic'
        o = {'@type': t, 'name': f['n'], 'address': {'@type': 'PostalAddress', 'streetAddress': f['a'], 'addressRegion': PREFS[f['p'] - 1], 'addressCountry': 'JP'},
             'geo': {'@type': 'GeoCoordinates', 'latitude': f['lat'], 'longitude': f['lng']}, 'medicalSpecialty': SCHEMA_SPEC.get(s['k'])}
        if f['u']: o['url'] = f['u']
        els.append({'@type': 'ListItem', 'position': k + 1, 'item': o})
    return {'@context': 'https://schema.org', '@type': 'ItemList', 'name': name, 'numberOfItems': len(fs), 'itemListElement': els}

def sortf(fs, k): return sorted(fs, key=lambda f: (-f['cnt'][k], -f['sd'][k], f['n']))
def spec_chips(cur, links):
    """links: [(spec, href, count)]"""
    return '<nav class="chips" aria-label="専門医の種類">' + ''.join(
        f'<a class="chip" href="{E(h)}" style="--c:{COLOR.get(s["k"], "#0B6A73")}"{CUR if s is cur else ""}>{E(s["label"])} <b>{n}名</b></a>' for s, h, n in links) + '</nav>'

# ---- 書き出し ----
# 前回の内容と同じページは sitemap の更新日を変えない
OLD, OLDMOD = {}, {}
for dp, _, fns in os.walk(OUT):
    if 'index.html' in fns: OLD[os.path.relpath(dp, OUT).replace(os.sep, '/').replace('.', '', 1) if os.path.relpath(dp, OUT) == '.' else os.path.relpath(dp, OUT).replace(os.sep, '/')] = open(os.path.join(dp, 'index.html'), encoding='utf-8').read()
if os.path.exists(os.path.join(ROOT, 'sitemap.xml')):
    for u, lm in re.findall(r'<loc>([^<]+)</loc><lastmod>([^<]+)</lastmod>', open(os.path.join(ROOT, 'sitemap.xml'), encoding='utf-8').read()): OLDMOD[html.unescape(u)] = lm
shutil.rmtree(OUT, ignore_errors=True)
PAGES = []
byp = collections.defaultdict(list)
for f in FAC: byp[f['p']].append(f)

def tot(fs, k): return sum(1 for f in fs if f['cnt'][k]), sum(f['cnt'][k] for f in fs)

# 市区町村の中心（近くの市区町村の案内用）
cent = {}
for code in MN:
    fs = [f for f in FAC if in_area(f, code)]
    if fs: cent[code] = (sum(f['lat'] for f in fs) / len(fs), sum(f['lng'] for f in fs) / len(fs))
def dist(a, b): return math.hypot(a[0] - b[0], (a[1] - b[1]) * math.cos(math.radians(a[0])))

for p in range(1, 48):
    pn, ps, fs = PREFS[p - 1], PSLUG[p], byp[p]
    codes = sorted({c for f in fs if f['m'] for c in (f['m'], MN[f['m']]['parent']) if c}, key=lambda c: MN[c].get('ord', c))
    # 都道府県 × 専門医
    for s in SPECS:
        k = s['k']; sf = [f for f in fs if f['cnt'][k]]
        if not sf: continue
        nf, nd = tot(sf, k)
        rows = []
        for c in codes:
            cf = [f for f in sf if in_area(f, c)]
            if not cf: continue
            m = MN[c]; ind = MN[c]['parent'] is not None
            rows.append(f'<tr><td>{"　" if ind else ""}<a href="../{m["slug"]}/{k}/">{E(m.get("short", m["name"]))}</a></td><td class="n">{len(cf)}</td><td class="n">{sum(f["cnt"][k] for f in cf)}</td></tr>')
        top = sortf(sf, k)[:30]
        chips = spec_chips(s, [(o, f'../{o["k"]}/', tot(fs, o['k'])[1]) for o in SPECS if tot(fs, o['k'])[0]])
        body = f"""<p class="lead">{E(pn)}で{E(s['label'])}（{E(s['society'])}の認定）が在籍している病院・クリニックを、市区町村ごとにまとめています。</p>{chips}
<div class="stats"><div class="stat"><b>{num(nf)}</b><span>医療機関</span></div><div class="stat"><b>{num(nd)}</b><span>{E(s['label'])}（人）</span></div></div>
<h2>市区町村から探す</h2><div class="tw"><table><thead><tr><th>市区町村</th><th class="n">医療機関</th><th class="n">専門医</th></tr></thead><tbody>{''.join(rows)}</tbody></table></div>
<h2>{E(s['label'])}が多い医療機関</h2><ul class="cards">{''.join(card(f, s, '../../../') for f in top)}</ul>
<p><a class="btn o" href="../../../#{k}">{E(pn)}の{E(s['label'])}を地図で見る</a></p>"""
        page(f'{ps}/{k}', f'{pn}の{s["label"]}がいる病院・クリニック {num(nf)}施設｜{SITE}',
             f'{pn}で{s["label"]}（{s["society"]}認定）が在籍する医療機関{num(nf)}施設・専門医{num(nd)}名を市区町村別に一覧。指導医の人数、学会の認定施設、病床数も掲載。学会の公開名簿にもとづく無料の検索サイトです。',
             f'{pn}の{s["label"]}がいる医療機関', body, [('地域から探す', ''), (pn, ps), (s['label'], None)], COLOR.get(k), org_ld(top, s, f'{pn}の{s["label"]}がいる医療機関'))
        # 市区町村 × 専門医
        for c in codes:
            cf = sortf([f for f in sf if in_area(f, c)], k)
            if not cf: continue
            m = MN[c]; nf2, nd2 = tot(cf, k)
            area = [(o, f'../{o["k"]}/', tot([f for f in fs if in_area(f, c)], o['k'])[1]) for o in SPECS]
            chips = spec_chips(s, [x for x in area if x[2]])
            if m.get('city'):
                wards = [w for w in codes if MN[w]['parent'] == c]
                lst = f'<h2>{E(s["label"])}が多い医療機関</h2><p class="lead">区ごとの全施設は、上の区名から開けます。</p><ul class="cards">{"".join(card(f, s, "../../../../") for f in cf[:30])}</ul>'
                wl = '<ul class="grid">' + ''.join(f'<li><a href="../../{MN[w]["slug"]}/{k}/">{E(MN[w]["short"])}<span>{sum(1 for f in cf if f["m"] == w)}施設</span></a></li>' for w in wards if any(f['m'] == w for f in cf)) + '</ul>'
                lst = '<h2>区から探す</h2>' + wl + lst
            else:
                lst = f'<h2>医療機関の一覧（{len(cf)}施設）</h2><ul class="cards">{"".join(card(f, s, "../../../../") for f in cf)}</ul>'
            near = sorted((x for x in cent if x != c and MN[x]['p'] == p and not MN[x].get('city') and x != m.get('parent') and MN[x].get('parent') != c
                           and any(in_area(f, x) for f in sf)), key=lambda x: dist(cent[x], cent.get(c, cent[x])))[:8]
            nl = ('<h2>近くの市区町村</h2><ul class="grid">' + ''.join(f'<li><a href="../../{MN[x]["slug"]}/{k}/">{E(MN[x]["name"])}<span>{sum(1 for f in sf if in_area(f, x))}施設</span></a></li>' for x in near) + '</ul>') if near else ''
            par = MN[m['parent']] if m['parent'] else None
            full = m['name']
            title = f'{full}（{pn}）の{s["label"]}がいる病院・クリニック {nf2}施設｜{SITE}'
            desc = f'{pn}{m["full"] if not par else full}で{s["label"]}（{s["society"]}認定）が在籍する医療機関{nf2}施設・専門医{nd2}名の一覧。' + '、'.join(f['n'] for f in cf[:3]) + ('など。' if len(cf) > 3 else '。') + '指導医の人数や学会の認定施設も地図とあわせて確認できます。'
            lead = f'<p class="lead">{E(pn)}{E(m["full"] if not par else full)}で、{E(s["label"])}（{E(s["society"])}の認定）が在籍している病院・クリニックの一覧です。専門医の多い順に並べています。</p>'
            body = f"""{lead}{chips}<div class="stats"><div class="stat"><b>{nf2}</b><span>医療機関</span></div><div class="stat"><b>{nd2}</b><span>{E(s['label'])}（人）</span></div></div>
{lst}{nl}<p><a class="btn o" href="../../../../?at={cent[c][0]:.5f},{cent[c][1]:.5f},{12 if m.get('city') else 13}#{k}">この地域を地図で見る</a></p>"""
            cr = [('地域から探す', ''), (pn, ps), (s['label'], f'{ps}/{k}')]
            if par: cr.append((par['name'], f'{ps}/{par["slug"]}/{k}'))
            cr.append((m.get('short', m['name']), None))
            page(f'{ps}/{m["slug"]}/{k}', title, desc, f'{full}の{s["label"]}がいる医療機関', body, cr, COLOR.get(k), org_ld(cf, s, f'{full}の{s["label"]}がいる医療機関'))
    # 都道府県のトップ
    cards = ''.join(f'<li><a href="{s["k"]}/" style="border-left:4px solid {COLOR.get(s["k"])}">{E(s["label"])}<span>{num(tot(fs, s["k"])[0])}施設・{num(tot(fs, s["k"])[1])}名</span></a></li>' for s in SPECS if tot(fs, s['k'])[0])
    rows = []
    for c in codes:
        m = MN[c]; cf = [f for f in fs if in_area(f, c)]
        cells = ''.join((f'<td class="n"><a href="{m["slug"]}/{s["k"]}/">{tot(cf, s["k"])[1]}</a></td>' if tot(cf, s['k'])[0] else '<td class="n">—</td>') for s in SPECS)
        rows.append(f'<tr><td>{"　" if m["parent"] else ""}{E(m.get("short", m["name"]))}</td>{cells}</tr>')
    body = f"""<p class="lead">{E(pn)}で、学会が認定した専門医が在籍している医療機関を、専門医の種類と市区町村から探せます。</p>
<h2>専門医の種類から探す</h2><ul class="grid big">{cards}</ul>
<h2>市区町村から探す</h2><p class="lead">数字は在籍している専門医の人数です。数字を押すと医療機関の一覧が開きます。</p>
<div class="tw"><table><thead><tr><th>市区町村</th>{''.join(f'<th class="n">{E(s["short"])}</th>' for s in SPECS)}</tr></thead><tbody>{''.join(rows)}</tbody></table></div>"""
    page(ps, f'{pn}の専門医がいる病院・クリニック（{"・".join(s["short"] for s in SPECS)}）｜{SITE}',
         f'{pn}で{"・".join(s["label"] for s in SPECS)}が在籍する医療機関を市区町村別に探せます。学会の公開名簿にもとづき、専門医・指導医の人数や認定施設を掲載した無料の検索サイトです。',
         f'{pn}の専門医を探す', body, [('地域から探す', ''), (pn, None)])

# 全国
reg = ''
for rn, a, b in REGIONS:
    reg += f'<h2 class="reg">{rn}</h2><ul class="grid">' + ''.join(f'<li><a href="{PSLUG[p]}/">{PREFS[p - 1]}<span>{num(len(byp[p]))}施設</span></a></li>' for p in range(a, b + 1)) + '</ul>'
stats = ''.join(f'<div class="stat" style="--c:{COLOR.get(s["k"])}"><b>{num(tot(FAC, s["k"])[1])}</b><span>{E(s["label"])}（{num(tot(FAC, s["k"])[0])}施設）</span></div>' for s in SPECS)
page('', f'地域から専門医を探す（都道府県・市区町村別）｜{SITE}',
     f'全国の{"・".join(s["label"] for s in SPECS)}が在籍する病院・クリニックを、都道府県・市区町村から探せます。学会の公開名簿にもとづく非営利の無料サイトです。',
     '地域から専門医を探す', f'<p class="lead">都道府県を選ぶと、市区町村ごとの医療機関の一覧が開きます。地図から探す場合は<a href="../">こちら</a>。</p><div class="stats">{stats}</div>{reg}', [('地域から探す', None)])

# sitemap.xml（地図ページ＋地域別ページ）。地図ページの更新日は名簿データが変わったときだけ進める
_h = __import__('hashlib').sha1(open(os.path.join(ROOT, 'map.json'), 'rb').read()).hexdigest()[:12]
_hp = os.path.join(ROOT, 'tools', '.area_datahash')
ROOTCHANGED = not os.path.exists(_hp) or open(_hp).read().strip() != _h
open(_hp, 'w').write(_h)
sm = ['<?xml version="1.0" encoding="UTF-8"?>', '<urlset xmlns="http://www.sitemaps.org/schemas/sitemap/0.9">', f'<url><loc>{BASE}</loc><lastmod>{OLDMOD.get(BASE, TODAY) if not ROOTCHANGED else TODAY}</lastmod></url>']
sm += [f'<url><loc>{E(u)}</loc><lastmod>{lm or TODAY}</lastmod></url>' for u, lm in PAGES]
sm.append('</urlset>')
open(os.path.join(ROOT, 'sitemap.xml'), 'w', encoding='utf-8').write('\n'.join(sm) + '\n')
print(f'area pages: {len(PAGES)}  facilities: {len(FAC)}  municipality not found: {miss}')
