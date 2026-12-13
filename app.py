import json, os, re, time, urllib.request, urllib.parse
from difflib import SequenceMatcher

BASE = os.path.dirname(os.path.abspath(__file__))
SITE = 'https://gamevault-pro-8th.pages.dev'
LOG = os.path.join(BASE, 'BOT-LOG.txt')
TOKEN = os.environ.get('TELEGRAM_TOKEN') or open(os.path.join(BASE, 'BOT-TOKEN.txt'), encoding='utf-8').read().strip()
API = f'https://api.telegram.org/bot{TOKEN}'
PAGE_SIZE = 5
DUP_WINDOW = 90  # seconds: same query+result in same chat is not resent

def log(msg):
    line = f'[{time.strftime("%Y-%m-%d %H:%M:%S")}] {msg}'
    print(line, flush=True)
    try:
        with open(LOG, 'a', encoding='utf-8') as f:
            f.write(line + '\n')
    except Exception:
        pass

def esc(s):
    return (s or '').replace('&', '&amp;').replace('<', '&lt;').replace('>', '&gt;')

def norm_en(s):
    s = (s or '').lower().replace('\u2019', "'").replace('\u2018', "'")
    s = re.sub(r'[^a-z0-9 ]', ' ', s)
    return re.sub(r'\s+', ' ', s).strip()

def norm_ar(s):
    s = (s or '').lower()
    s = re.sub(r'[\u064b-\u0652\u0670\u0640]', '', s)
    s = s.replace('أ', 'ا').replace('إ', 'ا').replace('آ', 'ا').replace('ٱ', 'ا')
    s = s.replace('ة', 'ه')
    s = re.sub(r'[^\u0621-\u064a0-9a-z ]', ' ', s)
    return re.sub(r'\s+', ' ', s).strip()

GAMES = json.load(open(os.path.join(BASE, 'games.json'), encoding='utf-8'))
for g in GAMES:
    g['_n'] = norm_en(g['en'])
    g['_ns'] = g['_n'].replace(' ', '')
    g['_toks'] = set(g['_n'].split())
    g['_arn'] = norm_ar(g.get('ar', ''))
    g['_arns'] = g['_arn'].replace(' ', '')
    g['_artoks'] = set(g['_arn'].split())
log(f'index loaded: {len(GAMES)} games')

BY_SLUG = {g['slug']: g for g in GAMES}
POPULAR = ['elden-ring', 'grand-theft-auto-v', 'red-dead-redemption-2', 'cyberpunk-2077',
           'the-witcher-3-wild-hunt', 'god-of-war-ragnarok', 'baldur-s-gate-3',
           'hogwarts-legacy', 'sekiro', 'terraria', 'skyrim-anniversary-edition']

ALIASES = {
    'gta v': 'grand-theft-auto-v', 'gta 5': 'grand-theft-auto-v', 'gta5': 'grand-theft-auto-v',
    'grand theft auto 5': 'grand-theft-auto-v', 'grand theft auto v': 'grand-theft-auto-v',
    'rdr2': 'red-dead-redemption-2', 'rdr 2': 'red-dead-redemption-2',
    'mw3': 'call-of-duty-modern-warfare-iii', 'mw iii': 'call-of-duty-modern-warfare-iii',
    'modern warfare 3': 'call-of-duty-modern-warfare-iii',
    'mk11': 'mortal-kombat-11', 'mk 11': 'mortal-kombat-11',
    'witcher 3': 'the-witcher-3-wild-hunt',
    's shadows die twice': 'sekiro',
}

def score_game(q, g):
    best = 0.0
    if q['en']:
        s = SequenceMatcher(None, q['en'], g['_n']).ratio()
        s2 = SequenceMatcher(None, q['ens'], g['_ns']).ratio()
        inter = len(q['entoks'] & g['_toks'])
        s3 = inter / max(len(q['entoks']), len(g['_toks']), 1)
        best = max(best, s, s2, s3)
        if q['en'] in g['_n']:
            best = max(best, 0.92)
        if q['ens'] and g['_ns'] and (q['ens'] in g['_ns'] or g['_ns'] in q['ens']):
            best = max(best, 0.9)
    if q['ar']:
        s = SequenceMatcher(None, q['ar'], g['_arn']).ratio()
        s2 = SequenceMatcher(None, q['ars'], g['_arns']).ratio()
        inter = len(q['artoks'] & g['_artoks'])
        s3 = inter / max(len(q['artoks']), len(g['_artoks']), 1)
        best = max(best, max(s, s2, s3) * 0.99)
        if q['ar'] and g['_arn'] and q['ar'] in g['_arn']:
            best = max(best, 0.91)
    return best

def make_query(query):
    en = norm_en(query)
    ar = norm_ar(query)
    return {'raw': query, 'en': en, 'ens': en.replace(' ', ''), 'entoks': set(en.split()),
            'ar': ar, 'ars': ar.replace(' ', ''), 'artoks': set(ar.split())}

def ranked(query, topn=60, min_score=0.50):
    q = make_query(query)
    scored = []
    for g in GAMES:
        s = score_game(q, g)
        if s >= min_score:
            scored.append((s, g))
    scored.sort(key=lambda x: x[0], reverse=True)
    # dedupe by slug (index already unique, safety net)
    seen = set(); out = []
    for s, g in scored:
        if g['slug'] in seen:
            continue
        seen.add(g['slug']); out.append((round(s, 3), g))
        if len(out) >= topn:
            break
    return out

TOKEN_FREQ = {}
for _g in GAMES:
    for _t in _g['_toks']:
        TOKEN_FREQ[_t] = TOKEN_FREQ.get(_t, 0) + 1
    for _t in _g['_artoks']:
        TOKEN_FREQ['ar:' + _t] = TOKEN_FREQ.get('ar:' + _t, 0) + 1

def prefix_candidates(q, limit=60):
    out = []
    for g in GAMES:
        matched = []
        if q['ens']:
            matched += [t for t in g['_toks'] if t.startswith(q['ens'])]
            if g['_n'].startswith(q['ens']):
                matched.append(g['_n'].split()[0])
        if q['ars']:
            matched += ['ar:' + t for t in g['_artoks'] if t.startswith(q['ars'])]
        if matched:
            freq = max(TOKEN_FREQ.get(t, 0) for t in matched)
            starts = 0 if (g['_n'].startswith(q['ens']) if q['ens'] else False) or \
                          (q['ars'] and g['_arn'].startswith(q['ars'])) else 1
            out.append((starts, -freq, len(g['en']), g['en'].lower(), g))
    out.sort(key=lambda x: (x[0], x[1], x[2], x[3]))
    seen = set(); res = []
    for _, _, _, _, g in out:
        if g['slug'] in seen:
            continue
        seen.add(g['slug']); res.append(g)
        if len(res) >= limit:
            break
    return res

def decide(query):
    q = make_query(query)
    # alias shortcut
    key = ' '.join(q['en'].split())
    if key in ALIASES and ALIASES[key] in BY_SLUG:
        return ('direct', [BY_SLUG[ALIASES[key]]], q)
    # short fragments (1-2 chars): never a single direct guess -> "هل تقصد؟" suggestions
    meaningful = q['ens'] or q['ars']
    if len(meaningful) < 3:
        cands = prefix_candidates(q)
        if cands:
            return ('choice', cands, q)
        return ('none', [], q)
    res = ranked(query, topn=60, min_score=0.50)
    if not res:
        return ('none', [], q)
    best_s, best_g = res[0]
    second_s = res[1][0] if len(res) > 1 else 0.0
    # token coverage for a confident direct hit
    qtoks = q['entoks'] | q['artoks']
    gtoks = best_g['_toks'] | best_g['_artoks']
    coverage = len(qtoks & gtoks) / max(len(qtoks), 1) if qtoks else 0.0
    ns_ratio = 0.0
    if q['ens'] and best_g['_ns']:
        ns_ratio = max(ns_ratio, SequenceMatcher(None, q['ens'], best_g['_ns']).ratio())
    if q['ars'] and best_g['_arns']:
        ns_ratio = max(ns_ratio, SequenceMatcher(None, q['ars'], best_g['_arns']).ratio())
    strong = (best_s >= 0.88 and (best_s - second_s >= 0.08 or best_s >= 0.97)
              and (coverage >= 0.5 or ns_ratio >= 0.9))
    if strong:
        return ('direct', [best_g], q)
    if best_s >= 0.55:
        return ('choice', [g for _, g in res], q)
    return ('none', [], q)

def api(method, data=None, timeout=40):
    url = f'{API}/{method}'
    if data is None:
        with urllib.request.urlopen(url, timeout=timeout) as r:
            return json.load(r)
    body = urllib.parse.urlencode(data).encode()
    req = urllib.request.Request(url, data=body)
    with urllib.request.urlopen(req, timeout=timeout) as r:
        return json.load(r)

RESTART_BTN = {'text': '🔄 بدء المحادثة من جديد', 'callback_data': 'restart'}

def welcome_text():
    return ('👋 أهلًا بك في <b>GameVault</b> 🎮\n\n'
            'ابحث عن أي لعبة — اكتب اسمها كاملًا بالإنجليزية أو العربية وسأعطيك رابطها المباشر في الموقع.\n'
            'مثال: <code>elden ring</code> أو <code>god of war</code>\n\n'
            f'🌐 الموقع: {SITE}\n'
            '✏️ حتى لو فيها أخطاء إملائية بسيطة، سأفهمها. وإذا تشابهت الأسماء سأعرض عليك الخيارات على صفحات.')

def send(chat_id, text, buttons=None):
    data = {'chat_id': chat_id, 'text': text, 'parse_mode': 'HTML', 'disable_web_page_preview': 'true'}
    if buttons:
        data['reply_markup'] = json.dumps({'inline_keyboard': buttons})
    return api('sendMessage', data)

def edit_text(chat_id, message_id, text, buttons=None):
    data = {'chat_id': chat_id, 'message_id': message_id, 'text': text,
            'parse_mode': 'HTML', 'disable_web_page_preview': 'true'}
    if buttons:
        data['reply_markup'] = json.dumps({'inline_keyboard': buttons})
    return api('editMessageText', data)

def direct_text(g):
    ar = f' ({esc(g["ar"])})' if g.get('ar') else ''
    return (f'🎮 <b>{esc(g["en"].title())}</b>{ar}\n\n'
            f'🌐 رابط اللعبة: {SITE}/?game={g["slug"]}\n'
            f'الموقع: {SITE}')

# per-chat state: choice pagination + duplicate guard
CHOICES = {}   # chat_id -> {'query': str, 'slugs': [..], 'page': int}
LAST_SENT = {} # chat_id -> (key, slug_or_kind, ts)

def is_duplicate(chat_id, key):
    now = time.time()
    prev = LAST_SENT.get(chat_id)
    if prev and prev[0] == key and now - prev[2] < DUP_WINDOW:
        return True
    return False

def mark_sent(chat_id, key):
    LAST_SENT[chat_id] = (key, '', time.time())

def choice_view(chat_id):
    st = CHOICES.get(chat_id)
    if not st:
        return None, None
    slugs = st['slugs']
    pages = max(1, (len(slugs) + PAGE_SIZE - 1) // PAGE_SIZE)
    page = min(max(st['page'], 0), pages - 1)
    st['page'] = page
    chunk = slugs[page * PAGE_SIZE:(page + 1) * PAGE_SIZE]
    start = page * PAGE_SIZE + 1
    end = page * PAGE_SIZE + len(chunk)
    text = (f'🤔 <b>هل تقصد؟</b> نتائج «{esc(st["query"])}»\n'
            f'📄 صفحة {page + 1} من {pages} • عرض {start}–{end} من {len(slugs)} نتيجة\n'
            'اختر اللعبة:')
    btns = [[{'text': f'🎮 {BY_SLUG[s]["en"].title()}', 'callback_data': f'pick:{s}'}] for s in chunk if s in BY_SLUG]
    nav = []
    if page > 0:
        nav.append({'text': '⬅️ السابق', 'callback_data': 'page:prev'})
    if page < pages - 1:
        nav.append({'text': f'التالي ➡️ (صفحة {page + 2})', 'callback_data': 'page:next'})
    if nav:
        btns.append(nav)
    btns.append([RESTART_BTN])
    return text, btns

def games_text():
    lines = ['🔥 <b>أشهر الألعاب</b>\n']
    for s in POPULAR:
        g = BY_SLUG.get(s)
        if g:
            lines.append(f'• <a href="{SITE}/?game={s}">{esc(g["en"].title())}</a>')
    lines.append('\nابحث عن أي لعبة أخرى بكتابة اسمها كاملًا.')
    return '\n'.join(lines)

def handle_search(chat_id, query):
    kind, cands, q = decide(query)
    qn_key = (q['en'] or q['ar'])
    if kind == 'short':
        if is_duplicate(chat_id, 'short:' + qn_key):
            log(f'search chat={chat_id} q={query!r} -> short-dup-skip')
            return
        mark_sent(chat_id, 'short:' + qn_key)
        send(chat_id, '✍️ اكتب اسم اللعبة كاملًا لأبحث عنها (حرف أو حرفان لا يكفيان).\n'
                      'مثال: <code>assassin creed</code> أو <code>elden ring</code>', [[RESTART_BTN]])
        log(f'search chat={chat_id} q={query!r} -> short')
        return
    if kind == 'direct':
        g = cands[0]
        key = 'direct:' + qn_key + ':' + g['slug']
        if is_duplicate(chat_id, key):
            log(f'search chat={chat_id} q={query!r} -> dup-skip {g["slug"]}')
            return
        mark_sent(chat_id, key)
        send(chat_id, direct_text(g), [[RESTART_BTN]])
    elif kind == 'choice':
        key = 'choice:' + qn_key
        if is_duplicate(chat_id, key):
            log(f'search chat={chat_id} q={query!r} -> dup-skip choice')
            return
        mark_sent(chat_id, key)
        CHOICES[chat_id] = {'query': query.strip(), 'slugs': [g['slug'] for g in cands], 'page': 0}
        text, btns = choice_view(chat_id)
        send(chat_id, text, btns)
    else:
        key = 'none:' + qn_key
        if is_duplicate(chat_id, key):
            return
        mark_sent(chat_id, key)
        send(chat_id, '😕 لم أجد لعبة مطابقة. جرّب الاسم الإنجليزي الكامل أو جزءًا أطول منه.\n'
                      'مثال: <code>witcher</code> أو <code>call of duty</code>', [[RESTART_BTN]])
    log(f'search chat={chat_id} q={query!r} -> {kind}')

BOT_NAME = ''

def already_running():
    pidfile = os.path.join(BASE, 'bot.pid')
    try:
        if os.path.exists(pidfile):
            pid = int(open(pidfile, encoding='utf-8').read().strip())
            if pid != os.getpid():
                import ctypes
                h = ctypes.windll.kernel32.OpenProcess(0x1000, False, pid)
                if h:
                    ctypes.windll.kernel32.CloseHandle(h)
                    return True
    except Exception:
        pass
    try:
        with open(pidfile, 'w', encoding='utf-8') as f:
            f.write(str(os.getpid()))
    except Exception:
        pass
    return False

def handle_update(upd):
    if 'callback_query' in upd:
        cq = upd['callback_query']
        data = cq.get('data', '')
        chat_id = cq['message']['chat']['id']
        mid = cq['message'].get('message_id')
        try:
            api('answerCallbackQuery', {'callback_query_id': cq['id']})
        except Exception:
            pass
        if data == 'restart':
            send(chat_id, welcome_text(), [[RESTART_BTN]])
        elif data.startswith('pick:'):
            g = BY_SLUG.get(data[5:])
            if g:
                send(chat_id, direct_text(g), [[RESTART_BTN]])
        elif data in ('page:next', 'page:prev'):
            st = CHOICES.get(chat_id)
            if st:
                st['page'] += 1 if data == 'page:next' else -1
                text, btns = choice_view(chat_id)
                if text and mid:
                    try:
                        edit_text(chat_id, mid, text, btns)
                    except Exception as e:
                        log(f'edit error: {e}')
                        send(chat_id, text, btns)
        return
    msg = upd.get('message') or upd.get('channel_post')
    if not msg:
        return
    chat = msg['chat']
    chat_id = chat['id']
    is_group = chat.get('type') in ('group', 'supergroup')
    text = (msg.get('text') or '').strip()
    if not text:
        return
    cmd_text = re.sub(r'^/(\w+)@\w+', r'/\1', text)
    low = cmd_text.lower()
    if low.startswith('/start') or low.startswith('/restart'):
        send(chat_id, welcome_text(), [[RESTART_BTN]])
    elif low.startswith('/games'):
        send(chat_id, games_text(), [[RESTART_BTN]])
    elif low.startswith('/search'):
        q = cmd_text[len('/search'):].strip()
        if q:
            handle_search(chat_id, q)
        else:
            send(chat_id, 'اكتب اسم اللعبة بعد الأمر، مثال: <code>/search elden ring</code>', [[RESTART_BTN]])
    elif is_group:
        if BOT_NAME and f'@{BOT_NAME}' in text:
            q = text.split(f'@{BOT_NAME}', 1)[-1].strip()
            if q:
                handle_search(chat_id, q)
        return
    elif text.startswith('/'):
        send(chat_id, welcome_text(), [[RESTART_BTN]])
    else:
        handle_search(chat_id, text)


def start_health_server():
    import threading
    from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
    port = int(os.environ.get('PORT', '10000'))
    class H(BaseHTTPRequestHandler):
        def do_GET(self):
            body = b'ok GameVault bot'
            self.send_response(200)
            self.send_header('Content-Type', 'text/plain')
            self.send_header('Content-Length', str(len(body)))
            self.end_headers()
            self.wfile.write(body)
        def log_message(self, *a):
            pass
    srv = ThreadingHTTPServer(('0.0.0.0', port), H)
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    log(f'health server on :{port}')

def main():
    global BOT_NAME
    if already_running():
        log('another bot instance already running, exiting')
        return
    start_health_server()
    me = api('getMe')['result']
    BOT_NAME = me.get('username', '')
    log(f'Bot started @{BOT_NAME} games={len(GAMES)}')
    offset = None
    try:
        init = api('getUpdates', {'timeout': 0}, timeout=20)
        ups = init.get('result', [])
        if ups:
            offset = ups[-1]['update_id'] + 1
            log(f'drained {len(ups)} pending updates on start')
    except Exception as e:
        log(f'drain error: {e}')
    while True:
        try:
            params = {'timeout': 30}
            if offset:
                params['offset'] = offset
            r = api('getUpdates', params, timeout=40)
            for upd in r.get('result', []):
                offset = upd['update_id'] + 1
                try:
                    handle_update(upd)
                except Exception as e:
                    log(f'handler error: {e}')
        except Exception as e:
            log(f'error: {e}, retry in 10s')
            time.sleep(10)

if __name__ == '__main__':
    main()
