"""掲載の訂正・削除依頼を map.json / doctors.json に反映するツール。

使い方
  python3 tools/listing_requests.py pull     # GitHub Actions から呼ぶ（受付窓口の「反映待ち」を取ってきて反映）
  python3 tools/listing_requests.py add      # repository_dispatch の client_payload を登録して反映
  python3 tools/listing_requests.py apply    # requests/overrides.json の内容をすべて反映し直す（データ再作成後に実行）

- requests/overrides.json  … 反映済みの依頼（再作成したデータにも毎回かけ直す）。氏名は平文で残さずハッシュで持つ。
- requests/log.jsonl       … 申請・修正の履歴（1行1件、追記のみ）。氏名やメールアドレスは書かない。
  申請者のメールアドレスなどの詳しい申請歴は、運営者だけが見られる Google スプレッドシートに残る。

どの操作も「何度かけても同じ結果」になるように作ってある（すでに反映済みなら何もしない）。
"""
import json, hashlib, os, re, sys, datetime, collections

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
OV = os.path.join(ROOT, 'requests', 'overrides.json')
LOG = os.path.join(ROOT, 'requests', 'log.jsonl')
JST = datetime.timezone(datetime.timedelta(hours=9))
ACTIONS = ('delete', 'move', 'rename')


def norm(name):
    return re.sub(r'[\s　]+', '', name or '')


def name_hash(name):
    """GAS 側（Code.gs の nameHash）と同じ計算。"""
    return hashlib.sha256(('atlas:' + norm(name)).encode('utf-8')).hexdigest()[:24]


def now():
    return datetime.datetime.now(JST).isoformat(timespec='seconds')


def load(p, default):
    if not os.path.exists(p):
        return default
    with open(p, encoding='utf-8') as fh:
        return json.load(fh)


def dump(p, obj, compact=False):
    with open(p, 'w', encoding='utf-8') as fh:
        if compact:
            json.dump(obj, fh, ensure_ascii=False, separators=(',', ':'))
        else:
            json.dump(obj, fh, ensure_ascii=False, indent=1)
            fh.write('\n')


class Data:
    def __init__(self, root):
        self.root = root
        self.m = load(os.path.join(root, 'map.json'), None)
        self.d = load(os.path.join(root, 'doctors.json'), None)
        assert self.m and self.d is not None and len(self.m['f']) == len(self.d), 'map.json と doctors.json が対応していません'
        self.touched = set()

    def find_fac(self, fac):
        """施設を名前＋住所で探す。なければ同じ都道府県の同名施設。"""
        if not fac:
            return None
        F = self.m['f']
        for i, r in enumerate(F):
            if r[0] == fac.get('n') and r[1] == fac.get('a'):
                return i
        cands = [i for i, r in enumerate(F) if r[0] == fac.get('n') and (not fac.get('p') or r[2] == fac.get('p'))]
        return cands[0] if len(cands) == 1 else None

    def people(self, i, nh):
        return [k for k, x in enumerate(self.d[i][1]) if name_hash(x[0]) == nh]

    def take(self, nh, fac, exclude=None):
        """氏名ハッシュの人を施設（なければ同じ都道府県）から取り除き、取り除いた記録を返す。"""
        out = []
        i = self.find_fac(fac)
        spots = [i] if i is not None and i != exclude and self.people(i, nh) else []
        if not spots and fac and fac.get('p'):
            spots = [j for j, r in enumerate(self.m['f']) if r[2] == fac['p'] and j != exclude and self.people(j, nh)]
        for j in spots:
            ks = self.people(j, nh)
            out += [(j, self.d[j][1][k]) for k in ks]
            self.d[j][1] = [x for k, x in enumerate(self.d[j][1]) if k not in ks]
            self.touched.add(j)
        return out

    def recount(self):
        for i in self.touched:
            c = collections.Counter((x[2], x[3]) for x in self.d[i][1])
            self.m['f'][i][5] = sorted([[q, s, n] for (q, s), n in c.items()])
        self.touched = set()

    def save(self):
        self.recount()
        dump(os.path.join(self.root, 'map.json'), self.m, compact=True)
        dump(os.path.join(self.root, 'doctors.json'), self.d, compact=True)
        bump_cache(self.root)


def apply_one(D, it):
    """1件の依頼を反映。戻り値は (結果, 変更件数)。"""
    a, nh, fac = it['action'], it['name_h'], it.get('fac')
    if a == 'delete':
        got = D.take(nh, fac)
        return ('applied' if got else 'none', len(got))
    if a == 'move':
        to = D.find_fac(it.get('to'))
        if to is None:
            return ('target_not_found', 0)
        got = D.take(nh, fac, exclude=to)
        if D.people(to, nh):
            return ('applied' if got else 'already', len(got))
        if not got:
            return ('not_found', 0)
        x = got[0][1]
        D.d[to][1].append([x[0], -1, x[2], x[3]])
        D.touched.add(to)
        return ('applied', len(got))
    if a == 'rename':
        new = (it.get('new_name') or '').strip()
        if not new:
            return ('invalid', 0)
        n = 0
        i = D.find_fac(fac)
        spots = [i] if i is not None else [j for j, r in enumerate(D.m['f']) if fac and r[2] == fac.get('p')]
        for j in spots:
            for x in D.d[j][1]:
                if name_hash(x[0]) == nh and x[0] != new:
                    x[0] = new
                    n += 1
                    D.touched.add(j)
        return ('applied' if n else 'already', n)
    return ('invalid', 0)


def bump_cache(root):
    """index.html のデータ読み込みに付けた ?v= を更新し、古いキャッシュが残らないようにする。"""
    p = os.path.join(root, 'index.html')
    if not os.path.exists(p):
        return
    s = open(p, encoding='utf-8').read()
    v = datetime.datetime.now(JST).strftime('%Y%m%d%H%M%S')
    s2 = re.sub(r"(fetch\('(?:map|doctors)\.json\?v=)\d+", lambda mm: mm.group(1) + v, s)
    if s2 != s:
        open(p, 'w', encoding='utf-8').write(s2)


def validate(p):
    if not isinstance(p, dict):
        raise ValueError('payload がありません')
    if p.get('action') not in ACTIONS:
        raise ValueError('action が不正です')
    if not re.fullmatch(r'[0-9a-f]{24}', p.get('name_h') or ''):
        raise ValueError('name_h が不正です')
    if not re.fullmatch(r'R[0-9A-Za-z-]{6,40}', p.get('id') or ''):
        raise ValueError('id が不正です')
    fac = p.get('fac') or {}
    if not fac.get('n'):
        raise ValueError('fac が不正です')
    if p['action'] == 'move' and not (p.get('to') or {}).get('n'):
        raise ValueError('to が不正です')
    if p['action'] == 'rename' and not (1 <= len(norm(p.get('new_name'))) <= 30):
        raise ValueError('new_name が不正です')
    keep = ['id', 'action', 'name_h', 'fac', 'to', 'new_name', 'level', 'received']
    it = {k: p[k] for k in keep if p.get(k) not in (None, '')}
    it['fac'] = {k: fac[k] for k in ('n', 'a', 'p') if k in fac}
    if 'to' in it:
        it['to'] = {k: it['to'][k] for k in ('n', 'a', 'p') if k in it['to']}
    return it


def add_items(payloads):
    """依頼（payload の一覧）を登録して反映する。登録済みの依頼番号は飛ばす。戻り値は新しく登録した件数。"""
    ov = load(OV, {'version': 1, 'items': []})
    have = {x['id'] for x in ov['items']}
    new = []
    for p in payloads:
        try:
            it = validate(p)
        except ValueError as e:
            print('受け付けられない依頼を飛ばしました:', e)
            continue
        if it['id'] in have:
            continue
        have.add(it['id'])
        new.append(it)
    if not new:
        print('新しい依頼はありません')
        return 0
    D = Data(ROOT)
    for old in ov['items']:          # 以前の依頼もかけ直してから今回分を反映する（順番を保つ）
        apply_one(D, old)
    with open(LOG, 'a', encoding='utf-8') as fh:
        for it in new:
            it['applied'] = now()
            res, n = apply_one(D, it)
            ov['items'].append(it)
            entry = {'id': it['id'], 'received': it.get('received'), 'applied': it['applied'], 'action': it['action'],
                     'level': it.get('level'), 'facility': it['fac'].get('n'), 'name_h': it['name_h'], 'result': res, 'changed': n}
            if it['action'] == 'move':
                entry['to'] = it['to'].get('n')
            fh.write(json.dumps(entry, ensure_ascii=False) + '\n')
            print(f"{it['id']}: {it['action']} → {res}（{n}件）")
    D.save()
    dump(OV, ov)
    return len(new)


def cmd_add():
    ev = load(os.environ['GITHUB_EVENT_PATH'], {})
    add_items([ev.get('client_payload')])


def cmd_pull():
    """受付窓口（Google Apps Script）から「反映待ち」の依頼を取ってきて反映する。"""
    import urllib.request
    cfg = load(os.path.join(ROOT, 'requests', 'config.json'), {})
    url = cfg.get('gas_url')
    if not url:
        print('受付窓口の URL が未設定です（requests/config.json）')
        return
    with urllib.request.urlopen(url + ('&' if '?' in url else '?') + 'op=queue', timeout=60) as r:
        items = json.loads(r.read().decode('utf-8')).get('items', [])
    add_items(items)


def cmd_apply(root=ROOT):
    ov = load(OV, {'version': 1, 'items': []})
    D = Data(root)
    tally = collections.Counter()
    for it in ov['items']:
        res, n = apply_one(D, it)
        tally[res] += 1
    if D.touched:
        D.save()
    print('反映:', dict(tally) or 'なし')


if __name__ == '__main__':
    cmd = sys.argv[1] if len(sys.argv) > 1 else ''
    if cmd == 'add':
        cmd_add()
    elif cmd == 'pull':
        cmd_pull()
    elif cmd == 'apply':
        cmd_apply(sys.argv[2] if len(sys.argv) > 2 else ROOT)
    else:
        print(__doc__)
        sys.exit(1)
