"""Insert/refresh the AI chat block in site/template.html (idempotent).
usage: python3 apply_chat.py <template.html> [chat_api_url]
- replaces everything between <!-- AIC:BEGIN --> and <!-- AIC:END --> (or inserts before </body>)
- exposes window.SMAP (facility name + show on map) from the main script
"""
import sys, re, pathlib
tpl = pathlib.Path(sys.argv[1]); api = sys.argv[2] if len(sys.argv) > 2 else ''
blk = (pathlib.Path(__file__).with_name('chat-block.html')).read_text().replace('__CHAT_API__', api)
s = tpl.read_text()
wrapped = '<!-- AIC:BEGIN -->\n' + blk.strip() + '\n<!-- AIC:END -->\n'
if '<!-- AIC:BEGIN -->' in s:
    s = re.sub(r'<!-- AIC:BEGIN -->.*?<!-- AIC:END -->\n?', lambda m: wrapped, s, flags=re.S)
else:
    i = s.rfind('</body>')
    s = s[:i] + wrapped + s[i:] if i >= 0 else s.rstrip() + '\n' + wrapped
# main script hook: window.SMAP (inserted once, just before the doctors.json post-processing)
hook = ("// AIチャットから施設を地図で開くための入口\n"
        "window.SMAP={name:id=>F[id]?nm(F[id]):'',show(id){const f=F[id];if(!f)return;"
        "if(!filtered.includes(f)&&state.spec!=='all'){const t=document.querySelector('.stab[data-k=\"all\"]');if(t)t.click();else setSpec('all')}"
        "count(f);select(id,true)}};\n")
if 'window.SMAP=' not in s:
    anchor = 'docsP.then(det=>{det.forEach('
    assert anchor in s, 'anchor for SMAP hook not found'
    s = s.replace(anchor, hook + anchor, 1)
# select(): a facility hidden by the current filters has no marker — don't break on it
s = s.replace("if(fly){const m=markers.get(id);cluster.zoomToShowLayer(m,()=>{});",
              "if(fly){const m=markers.get(id);if(m)cluster.zoomToShowLayer(m,()=>{});", 1)
tpl.write_text(s)
print('ok', 'api=' + (api or '(none: chat hidden)'))
