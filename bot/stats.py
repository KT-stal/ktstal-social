#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""Статистика опублікованих дописів @kt_stal -> stats.json (ключ — slug допису).
Лише читання. Токен — із ~/.config/ktstal-social/ig_token, не друкується."""
import json, os, sys, urllib.request, urllib.parse, urllib.error, datetime
# Працює і на Mac, і в хмарі (GitHub Actions, хмара/.github/workflows/stats.yml). Шляхи — зі змінних оточення:
# STATS_DIR (stats.json, funnel-history.json, anna-funnel.json, site-funnel.json), QUEUE, NETS_STATE; CLOUD=1 — без GA4/Ringostat.
HERE = os.environ.get('STATS_DIR') or os.path.dirname(os.path.abspath(__file__))
QUEUE = os.environ.get('QUEUE') or os.path.join(HERE, '..', 'хмара', 'queue.json')
NETS_STATE = os.environ.get('NETS_STATE') or os.path.join(HERE, '..', 'мережі-стан.json')
TOK = os.environ.get('IG_TOKEN') or open(os.path.expanduser('~/.config/ktstal-social/ig_token')).read().strip()
def get(url, **params):
    if params: url += '?' + urllib.parse.urlencode(params)
    req = urllib.request.Request(url, headers={'Authorization': 'Bearer ' + TOK})
    try:
        with urllib.request.urlopen(req, timeout=60) as r: return json.loads(r.read().decode())
    except urllib.error.HTTPError as e:
        return {'_err': '%s %s' % (e.code, e.read().decode()[:200])}
def main():
    base = None
    for b in ('https://graph.facebook.com/v23.0', 'https://graph.instagram.com/v23.0'):
        for path in (os.environ.get('IG_USER_ID', '17841472173533249'),):
            r = get('%s/%s' % (b, path), fields='id,username,followers_count,media_count')
            if 'username' in r: base, me = b, r; break
        if base: break
    if not base: print('не вдалося визначити акаунт:', r.get('_err', '')[:160]); sys.exit(1)
    media = get('%s/%s/media' % (base, me['id']), fields='id,permalink,like_count,comments_count,media_product_type,media_type,timestamp', limit=100).get('data', [])
    q = json.load(open(QUEUE, encoding='utf-8'))
    code = lambda u: u.rstrip('/').split('/')[-1]
    by = {code(x['посилання']): x for x in q if x.get('посилання')}
    out, errs = {}, []
    for m in media:
        x = by.get(code(m.get('permalink', '')))
        if not x: continue
        slug = x['urls'][0].split('/m/')[1].split('/')[0]
        s = {'likes': m.get('like_count', 0), 'comments': m.get('comments_count', 0), 'posted': m.get('timestamp', '')[:16]}
        metrics = 'reach,saved,shares,views,total_interactions' + (',ig_reels_avg_watch_time' if m.get('media_product_type') == 'REELS' else '')
        r = get('%s/%s/insights' % (base, m['id']), metric=metrics)
        if '_err' in r: errs.append(r['_err'][:120])
        for d in r.get('data', []):
            v = d.get('values', [{}])[0].get('value', d.get('total_value', {}).get('value'))
            s[{'saved': 'saves', 'ig_reels_avg_watch_time': 'watch_ms'}.get(d['name'], d['name'])] = v
        out[slug] = s
    # Воронка акаунта по днях (для наскрізної аналітики реклами): перегляди профілю → кліки на сайт → натискання «Подзвонити» → діалоги в Direct
    fpath = os.path.join(HERE, 'funnel-history.json')
    funnel = json.load(open(fpath, encoding='utf-8')) if os.path.exists(fpath) else {}
    today = datetime.datetime.utcnow().replace(hour=0, minute=0, second=0, microsecond=0)
    for back in range(0, 8):
        d0 = today - datetime.timedelta(days=back); key = d0.strftime('%Y-%m-%d')
        r = get('%s/%s/insights' % (base, me['id']), metric='reach,profile_views,website_clicks,profile_links_taps,total_interactions',
                period='day', metric_type='total_value', since=int(d0.timestamp()), until=int((d0 + datetime.timedelta(days=1)).timestamp()))
        if '_err' in r: errs.append('funnel ' + r['_err'][:100]); continue
        row = funnel.get(key, {})
        for d in r.get('data', []): row[d['name']] = d.get('total_value', {}).get('value', 0)
        funnel[key] = row
    # Розмови й заявки Анни по мережах (файл щодня оновлює ранкове завдання з goagent MCP channel_funnel; дні за UTC)
    ap = os.path.join(HERE, 'anna-funnel.json')
    if os.path.exists(ap):
        try:
            for k, nets in (json.load(open(ap, encoding='utf-8')).get('days') or {}).items():
                if k in funnel and isinstance(nets, dict):
                    funnel[k]['anna_leads'] = sum((v or {}).get('leads', 0) for v in nets.values())
                    funnel[k]['anna_talks'] = sum((v or {}).get('dialogs', 0) + (v or {}).get('comments', 0) for v in nets.values())
        except Exception as e: errs.append('anna-funnel: ' + str(e)[:80])
    conv = get('%s/%s/conversations' % (base, me['id']), platform='instagram', fields='updated_time', limit=100).get('data', [])
    for c in conv:
        k = c.get('updated_time', '')[:10]
        if k in funnel: funnel[k]['dialogs'] = sum(1 for z in conv if z.get('updated_time', '')[:10] == k)
    funnel.setdefault(today.strftime('%Y-%m-%d'), {})['followers'] = me.get('followers_count')
    # Низ воронки: сайт і дзвінки з соцмереж (GA4 + Ringostat) — site_funnel.ts від сесії маркетингу, лише читання
    if os.environ.get('CLOUD'): pass
    else:
      try:
        import subprocess
        subprocess.run(['npx', 'tsx', os.path.join(HERE, 'site_funnel.ts')], cwd=os.path.expanduser('~/Documents/cla/projects/agent-platform'),
                       timeout=120, check=True, capture_output=True)
      except Exception as e: errs.append('site_funnel: ' + str(e)[:100])
    sp = os.path.join(HERE, 'site-funnel.json')
    if os.path.exists(sp):
        for k, v in json.load(open(sp, encoding='utf-8')).items():
            if k in funnel:
                a = v.get('all_networks') or v   # усі шість мереж; старий формат — лише Instagram + Facebook
                ev = a.get('events', {})
                funnel[k].update(site_sessions=a.get('sessions', 0), site_tel=ev.get('ClickTel', 0), site_calls=a.get('calls', 0),
                                 site_leads=ev.get('Form_send_all', 0) + ev.get('Viber', 0) + ev.get('Telegram', 0))
                if v.get('networks'): funnel[k]['nets'] = {n: d.get('sessions', 0) for n, d in v['networks'].items()}
    json.dump(funnel, open(fpath, 'w', encoding='utf-8'), ensure_ascii=False, indent=1, sort_keys=True)
    # Де який допис уже вийшов (для перемикача каналів на сторінці): Facebook — із черги, решта — з мережі-стан.json
    slug_of = {x['id']: x['urls'][0].split('/m/')[1].split('/')[0] for x in q if x.get('urls')}
    placed = {'facebook': {slug_of[x['id']]: x['fb_посилання'] for x in q if x.get('fb_посилання') and x['id'] in slug_of}}
    mp = NETS_STATE
    if os.path.exists(mp):
        for net, items in json.load(open(mp, encoding='utf-8')).items():
            placed[net] = {slug_of[i]: d for i, d in (items or {}).items() if i in slug_of}
    res = {'at': datetime.datetime.utcnow().strftime('%Y-%m-%dT%H:%MZ'), 'followers': me.get('followers_count'), 'posts': out, 'placed': placed,
           'funnel': {k: funnel[k] for k in sorted(funnel)[-14:]}}
    json.dump(res, open(os.path.join(HERE, 'stats.json'), 'w', encoding='utf-8'), ensure_ascii=False, indent=1)
    print(len(out), 'дописів; підписників', me.get('followers_count'), '; помилок статистики', len(errs), errs[:1])
if __name__ == '__main__': main()
