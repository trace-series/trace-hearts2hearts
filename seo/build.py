#!/usr/bin/env python3
"""Trace 検索用ページ（聖地ごとの静的ページ）を作るスクリプト。

アプリ本体（単一HTML）は聖地のデータを開いてから読み込むため、検索エンジンには
中身がほとんど見えない。このスクリプトは Supabase の「公開中の聖地」だけを読み、
聖地ごと・メンバーごと・シリーズごとのページとサイトマップを書き出す。

- 毎日 GitHub Actions が動かす（.github/workflows/seo-pages.yml）
- 公開の anon キーはアプリの HTML から読む（秘密の鍵は使わない）
- 書き出し先：spots/ と sitemap.xml（アプリ本体のファイルには触らない）
- ほかのグループに使うときは CONFIG を書き換える
"""
import hashlib
import html
import json
import math
import os
import re
import sys
import urllib.request
from datetime import datetime, timezone, timedelta

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))

CONFIG = {
    "group": "Hearts2Hearts",
    "group_ja": "Hearts2Hearts（ハツハ）",
    "fandom": "S2U",
    "app_name": "Trace H2H",
    "app_file": "trace-hearts2hearts.html",
    "base_url": "https://trace-series.github.io/trace-hearts2hearts/",
    "theme": "#7ec8e3",
    # Googleアナリティクスの計測ID（アプリ本体と同じ）。聖地一覧のページを見た人数を数える
    "ga_id": "G-0X2WGS4SNE",
    # 多言語の一覧ページを本番に出すか。False の間は index.html は日本語だけで、
    # 確認用の index-i18n-test.html（検索に出ない）だけに言語切替を付ける（2026-12-17）
    "i18n_live": False,
    # メンバーのページの住所（英字）。表示はカタカナのまま
    "members": {
        "ジウ": "jiwoo", "カルメン": "carmen", "ユハ": "yuha", "ステラ": "stella",
        "ジュウン": "juun", "エイナ": "ana", "イアン": "ian", "イェオン": "yeon",
    },
}

JST = timezone(timedelta(hours=9))
HANGUL = re.compile(r"[가-힣ᄀ-ᇿ㄰-㆏]")
PREFS = ["北海道", "青森県", "岩手県", "宮城県", "秋田県", "山形県", "福島県", "茨城県", "栃木県", "群馬県",
         "埼玉県", "千葉県", "東京都", "神奈川県", "新潟県", "富山県", "石川県", "福井県", "山梨県", "長野県",
         "岐阜県", "静岡県", "愛知県", "三重県", "滋賀県", "京都府", "大阪府", "兵庫県", "奈良県", "和歌山県",
         "鳥取県", "島根県", "岡山県", "広島県", "山口県", "徳島県", "香川県", "愛媛県", "高知県", "福岡県",
         "佐賀県", "長崎県", "熊本県", "大分県", "宮崎県", "鹿児島県", "沖縄県"]
ABROAD = [
    (re.compile(r"韓国|Korea|서울|Seoul|Jeju|済州|釜山|Busan|경기|인천|부산|제주|강원|-si\b|-gu\b|-do\b"), "韓国"),
    (re.compile(r"Hong Kong|香港"), "香港"),
    (re.compile(r"Macau|Macao|澳門|マカオ"), "マカオ"),
    (re.compile(r"Guam|グアム|Tumon|Tamuning"), "グアム"),
    (re.compile(r"New York|NY \d|Manhattan|Brooklyn|ニューヨーク"), "ニューヨーク"),
    (re.compile(r"Taipei|台北|Taiwan|台湾"), "台湾"),
    (re.compile(r"Bangkok|Thailand|タイ"), "タイ"),
    (re.compile(r"Singapore|シンガポール"), "シンガポール"),
]
NOT_PUBLIC_PHOTO = re.compile(r"bubble", re.I)  # bubble 由来の写真は外に出さない

# ── 多言語（2026-12-17）──
# 辞書は seo/i18n.json（正本はGoogleスプレッドシート「Trace × Muse 連絡帳」の「多言語辞書」シート）。
# ページのHTMLは日本語のまま（検索エンジン向け）。日本語以外の端末では、ページの中の小さなプログラムが表示だけ訳す。
# 言語の選択はアプリと同じ記録（tracehearts2hearts_lang）を使うので、アプリで選んだ言語で開く。
I18N_FILE = os.path.join(ROOT, "seo", "i18n.json")
I18N_PREFIXES = ("list.", "member.", "unit.", "seo.", "region.", "card.original_badge")
MEMBER_KEYS = {"全員": "member.all", "カルメン": "member.carmen", "ジウ": "member.jiwoo", "ユハ": "member.yuha", "ステラ": "member.stella",
               "ジュウン": "member.juun", "エイナ": "member.ana", "イアン": "member.ian", "イェオン": "member.yeon"}


def i18n_dict():
    try:
        d = json.load(open(I18N_FILE, encoding="utf-8"))
    except Exception:
        return {}
    return {k: v for k, v in d.items() if k.startswith(I18N_PREFIXES)}


def tr(key, ja, **vars_):
    """日本語をそのまま出しつつ、訳すための印（data-i18n）を付ける"""
    attrs = ' data-i18n="%s"' % esc(key)
    if vars_:
        attrs += " data-i18n-vars='%s'" % esc(json.dumps(vars_, ensure_ascii=False))
    return "<span%s>%s</span>" % (attrs, esc(ja))


I18N_JS = r"""
(function(){
var L=['ja','en','ko','zh-TW','zh-CN'],K='tracehearts2hearts_lang';
function det(){try{var q=new URLSearchParams(location.search).get('lang');if(q&&L.indexOf(q)>=0){try{localStorage.setItem(K,q)}catch(e){}return q}}catch(e){}
try{var s=localStorage.getItem(K);if(s&&L.indexOf(s)>=0)return s}catch(e){}
var ls=navigator.languages&&navigator.languages.length?navigator.languages:[navigator.language||'ja'];
for(var i=0;i<ls.length;i++){var l=String(ls[i]||'').toLowerCase();if(l.indexOf('ja')===0)return'ja';if(l.indexOf('ko')===0)return'ko';if(l.indexOf('zh')===0)return/hant|tw|hk|mo/.test(l)?'zh-TW':'zh-CN';if(l.indexOf('en')===0)return'en'}return'en'}
var lang=det(),idx=Math.max(0,L.indexOf(lang));
function t(k,v){var r=D[k],s=r?(r[idx]||r[0]):k;if(v)for(var x in v)s=s.split('{'+x+'}').join(v[x]);return s}
function dur(m){m=+m;if(m<60)return t('unit.min',{n:Math.max(m,1)});if(m<2880)return t('unit.hour',{n:Math.floor(m/60)})+(m%60?t('unit.min',{n:m%60}):'');return t('unit.day',{n:Math.floor(m/1440)})}
function apply(){
 var sel=document.getElementById('lang-sel');if(sel){sel.value=lang;sel.onchange=function(){try{localStorage.setItem(K,sel.value)}catch(e){}var u=new URL(location.href);u.searchParams.delete('lang');u.hash='';var n=u.toString();if(n===location.href||n+'#'===location.href)location.reload();else location.replace(n)}}
 if(lang==='ja')return;
 document.documentElement.lang=lang;
 if(TK)document.title=t(TK[0],TK[1]);
 document.querySelectorAll('.p-ja').forEach(function(el){el.textContent=el.getAttribute('data-'+(lang.indexOf('zh')===0?'zh':'en'))});
 document.querySelectorAll('[data-i18n]').forEach(function(el){var v={};try{v=JSON.parse(el.getAttribute('data-i18n-vars')||'{}')}catch(e){}
  for(var x in v){if(typeof v[x]==='string'&&v[x].indexOf('mins:')===0)v[x]=dur(v[x].slice(5));}
  el.textContent=t(el.getAttribute('data-i18n'),v)});
 document.querySelectorAll('.mems').forEach(function(el){var ns=el.querySelectorAll('[data-i18n]');if(ns.length>1)el.querySelectorAll('.sep').forEach(function(s){s.textContent=', '})});
}
if(document.readyState==='loading')document.addEventListener('DOMContentLoaded',apply);else apply();
})();
"""


def i18n_head(title_i18n=None):
    d = i18n_dict()
    tk = json.dumps(list(title_i18n) if title_i18n else None, ensure_ascii=False)
    return "<script>var D=%s;var TK=%s;%s</script>" % (json.dumps(d, ensure_ascii=False, separators=(",", ":")).replace("</", "<\\/"), tk.replace("</", "<\\/"), I18N_JS)


LANG_SEL = ('<select id="lang-sel" aria-label="Language" style="float:right;font-size:13px;border:1px solid var(--line);border-radius:8px;padding:2px 4px;background:#fff">'
            '<option value="ja">日本語</option><option value="en">English</option><option value="ko">한국어</option>'
            '<option value="zh-TW">繁體中文</option><option value="zh-CN">简体中文</option></select>')


def region_html(label):
    """地域の見出し（東京都・韓国など）。辞書の region.* に日本語が一致するものだけ訳す"""
    for k, v in i18n_dict().items():
        if k.startswith("region.") and v and v[0] == label:
            return tr(k, label)
    return esc(label)


def member_html(s):
    """メンバー名（訳せるよう1人ずつ印を付ける）"""
    ms = members_of(s)
    if not ms or ms == ["全員"]:
        return tr("member.all", "全員")
    return '<span class="mems">' + '<span class="sep">・</span>'.join(tr(MEMBER_KEYS[m], m) if m in MEMBER_KEYS else esc(m) for m in ms) + "</span>"


def esc(t):
    return html.escape(str(t if t is not None else ""), quote=True)


def read_env():
    url = os.environ.get("SUPABASE_URL")
    key = os.environ.get("SUPABASE_ANON_KEY")
    if url and key:
        return url, key
    src = open(os.path.join(ROOT, CONFIG["app_file"]), encoding="utf-8").read()
    url = re.search(r"SUPABASE_URL\s*=\s*['\"]([^'\"]+)", src).group(1)
    key = re.search(r"SUPABASE_ANON_KEY\s*=\s*['\"]([^'\"]+)", src).group(1)
    return url, key


def fetch(url, key, path):
    req = urllib.request.Request(url + "/rest/v1/" + path, headers={"apikey": key, "Authorization": "Bearer " + key})
    with urllib.request.urlopen(req, timeout=60) as r:
        return json.loads(r.read().decode("utf-8"))


HANGUL_PAREN = re.compile(r"[（(][^（）()]*[가-힣][^（）()]*[）)]")
HANGUL_WITH_KANA = re.compile(r"[가-힣][가-힣\s&]*[（(]([゠-ヿ・ー\s]+)[）)]")
HANGUL_RUN = re.compile(r"[가-힣][가-힣\s&·]*")


def clean_text(t):
    """本人のルール：スポット名・シリーズ名・説明文にハングルを出さない。
    「한글（カタカナ）」はカタカナに置き換え、ハングルの括弧書きは外し、残りのハングルの語も外す。"""
    t = t or ""
    t = HANGUL_WITH_KANA.sub(lambda m: m.group(1).strip(), t)
    for _ in range(4):  # 入れ子の括弧に対応
        t2 = HANGUL_PAREN.sub("", t)
        if t2 == t:
            break
        t = t2
    t = HANGUL_RUN.sub(" ", t)
    t = re.sub(r"[（(]\s*[）)]", "", t)
    return re.sub(r"\s+", " ", t).strip(" 　/／-")


def clean_name(name):
    n = clean_text(name)
    return n or (name or "").strip()


def area_of(addr):
    a = addr or ""
    for p in PREFS:
        if p in a:
            return "日本", p
    # 海外の判定を先にする（「済州特別自治道」の「道」を日本の住所と見間違えないため）
    for rx, label in ABROAD:
        if rx.search(a):
            return "海外", label
    if "〒" in a or re.search(r"[都道府県]", a[:12]):
        return "日本", "日本"
    return "海外", "その他の海外"


def city_of(addr):
    a = re.sub(r"〒\d{3}-\d{4}\s*", "", addr or "")
    for p in PREFS:
        if a.startswith(p):
            m = re.match(re.escape(p) + r"([^0-9０-９\s]{1,8}?[市区町村郡])", a)
            if m:
                return p + m.group(1)
            return p
    return ""


def members_of(s):
    return [m.strip() for m in (s or "").split(",") if m.strip()]


def member_label(s):
    ms = members_of(s)
    if not ms or ms == ["全員"]:
        return "全員"
    return "・".join(ms)


def slug(text):
    return hashlib.md5(text.encode("utf-8")).hexdigest()[:10]


def km(a, b):
    r = 6371.0
    la1, la2 = math.radians(a["lat"]), math.radians(b["lat"])
    dla = la2 - la1
    dlo = math.radians(b["lng"] - a["lng"])
    h = math.sin(dla / 2) ** 2 + math.cos(la1) * math.cos(la2) * math.sin(dlo / 2) ** 2
    return 2 * r * math.asin(math.sqrt(h))


CSS = """
:root{--ink:#1d2330;--sub:#5d6676;--line:#e3e8ef;--bg:#ffffff;--card:#f4f8fb;--ac:%(theme)s;--ac2:#2f7fa8}
*{box-sizing:border-box}body{margin:0;background:var(--bg);color:var(--ink);font:16px/1.75 -apple-system,BlinkMacSystemFont,"Hiragino Sans","Noto Sans JP",sans-serif}
a{color:var(--ac2)}header,main,footer{max-width:760px;margin:0 auto;padding:16px}
header{border-bottom:1px solid var(--line)}header a{text-decoration:none;font-weight:700;color:var(--ink)}
.crumb{font-size:13px;color:var(--sub)}.crumb a{color:var(--sub)}
h1{font-size:26px;line-height:1.35;margin:10px 0 6px}h2{font-size:19px;margin:28px 0 8px}
.lead{color:var(--sub);margin:0 0 12px}
.cta{display:block;text-align:center;background:var(--ac2);color:#fff;font-weight:700;text-decoration:none;border-radius:12px;padding:14px;margin:16px 0}
.cta small{display:block;font-weight:400;opacity:.9}
.photos{display:flex;gap:8px;overflow-x:auto;padding-bottom:4px}.photos img{height:220px;width:auto;border-radius:10px;background:var(--line)}
dl{display:grid;grid-template-columns:7em 1fr;gap:6px 12px;margin:0}dt{color:var(--sub)}dd{margin:0}
.badge{display:inline-block;font-size:13px;border:1px solid var(--ac2);color:var(--ac2);border-radius:999px;padding:0 10px;margin-right:6px}
ul.list{list-style:none;padding:0;margin:0}ul.list li{border-top:1px solid var(--line);padding:10px 0}ul.list li a{font-weight:700}
.meta{font-size:13px;color:var(--sub)}
.grid{display:grid;grid-template-columns:repeat(auto-fill,minmax(150px,1fr));gap:8px}.grid a{display:block;background:var(--card);border-radius:10px;padding:10px;text-decoration:none;color:var(--ink)}
footer{color:var(--sub);font-size:13px;border-top:1px solid var(--line);margin-top:32px}
""" % {"theme": CONFIG["theme"]}


def page(title, desc, canonical, body, crumbs, jsonld, image=None, prefix="", i18n=False, title_i18n=None):
    ld = "".join('<script type="application/ld+json">%s</script>' % json.dumps(x, ensure_ascii=False) for x in jsonld)
    def crumb_label(t):
        if t == CONFIG["group"] + "の聖地":
            return tr("seo.header_sub", t, group=CONFIG["group"])
        return esc(t)
    crumb_html = " ＞ ".join(('<a href="%s">%s</a>' % (esc(u), crumb_label(t))) if u else crumb_label(t) for t, u in crumbs)
    og_img = '<meta property="og:image" content="%s">' % esc(image) if image else ""
    ga = ('<script async src="https://www.googletagmanager.com/gtag/js?id={0}"></script>'
          '<script>window.dataLayer=window.dataLayer||[];function gtag(){{dataLayer.push(arguments);}}'
          'gtag("js",new Date());gtag("config","{0}",{{page_group:"seo"}});</script>').format(CONFIG["ga_id"]) if CONFIG.get("ga_id") else ""
    return f"""<!DOCTYPE html>
<html lang="ja"><head>{ga}<meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1">
<title>{esc(title)}</title><meta name="description" content="{esc(desc)}">
<link rel="canonical" href="{esc(canonical)}">
<meta property="og:type" content="article"><meta property="og:title" content="{esc(title)}"><meta property="og:description" content="{esc(desc)}"><meta property="og:url" content="{esc(canonical)}">{og_img}
<meta name="twitter:card" content="summary_large_image">
<style>{CSS}{ORIG_CSS}</style>{ld}{i18n_head(title_i18n) if i18n else ""}</head>
<body><header>{LANG_SEL if i18n else ""}<a href="{prefix}index.html">{tr("seo.header", CONFIG['group'] + "の聖地巡礼｜" + CONFIG['app_name'], group=CONFIG['group'], app=CONFIG['app_name'])}</a><div class="crumb">{crumb_html}</div></header>
<main>{body}</main>
<footer><p>{tr("seo.footer_about", CONFIG['app_name'] + "は、" + CONFIG['group_ja'] + "のメンバーが実際に訪れた場所を、出典つきで集めた聖地巡礼マップです。アプリでは、聖地をタップするとそのまま道案内でき、行きたい聖地を選ぶと回る順番も自動で組めます。巡礼の記録やポイントも貯まります。", app=CONFIG['app_name'], group=CONFIG['group'])}</p>
<p><a href="{prefix}../{esc(CONFIG['app_file'])}?from=seo">{tr("seo.open_app", CONFIG['app_name'] + "を開く", app=CONFIG['app_name'])}</a> ／ <a href="{prefix}index.html">{tr("seo.nav_list", "聖地の一覧")}</a> ／ <a href="{prefix}new.html">{tr("list.new_spots", "新着の聖地")}</a> ／ <a href="{prefix}original.html">{tr("list.badge_original", "Trace独自特定")}</a></p></footer>
</body></html>
"""


def parse_ts(t):
    if not t:
        return None
    try:
        return datetime.fromisoformat(t.replace("Z", "+00:00")).astimezone(JST)
    except ValueError:
        return None


def found_info(s):
    """独自特定の日時と、元の動画・投稿の公開から特定までの時間"""
    idt = parse_ts(s.get("identified_at"))
    pub = parse_ts(s.get("source_published_at"))
    when = f"{idt:%Y年%-m月%-d日 %H:%M}" if idt else ""
    took = ""
    if idt and pub and idt >= pub:
        mins = int((idt - pub).total_seconds() // 60)
        if mins < 60:
            took = f"{max(mins, 1)}分"
        elif mins < 48 * 60:
            took = f"{mins // 60}時間{mins % 60}分" if mins % 60 else f"{mins // 60}時間"
        else:
            took = f"{mins // 1440}日"
    return when, took


def took_mins(s):
    idt = parse_ts(s.get("identified_at"))
    pub = parse_ts(s.get("source_published_at"))
    return int((idt - pub).total_seconds() // 60) if idt and pub and idt >= pub else 0


def when_short(s):
    idt = parse_ts(s.get("identified_at"))
    return f"{idt:%Y/%-m/%-d %H:%M}" if idt else ""


ORIG_CSS = """
.orig{border:2px solid #d4a017;background:#fffaf0;border-radius:14px;padding:14px 16px;margin:20px 0}
.orig h2{margin:0 0 4px;color:#8a6500}.orig p.note{margin:0 0 8px;font-size:14px;color:var(--sub)}
.orig ul.list li{border-top:1px solid #f0e2b8}
.took{display:inline-block;background:#d4a017;color:#fff;font-weight:700;font-size:13px;border-radius:999px;padding:1px 10px;margin:4px 6px 0 0}
.when{font-size:13px;color:#8a6500}
.mark{color:#b8860b;font-size:13px;font-weight:700;margin-left:4px;text-decoration:none}
a.applink{display:inline-block;margin-top:4px;font-size:13px;font-weight:700;text-decoration:none;color:#fff;background:var(--ac2);padding:3px 10px;border-radius:12px}
a.navbtn{display:inline-block;font-weight:700;text-decoration:none;color:#fff;background:var(--ac2);padding:6px 12px;border-radius:14px}
.gmap{font-size:12px;color:var(--sub);margin-left:6px}
"""


def orig_li(s, prefix=""):
    a, b = area_of(s["address"])
    where = city_of(s["address"]) or b
    when, took = found_info(s)
    took_html = ('<span class="took">%s</span>' % tr("seo.took", f"⚡ 公開から{took}で特定", time="mins:%d" % took_mins(s))) if took else ""
    when_html = ('<span class="when">%s</span>' % tr("seo.identified", f"特定 {when}", date=when_short(s))) if when else ""
    return ('<li><a href="%s%s.html">%s</a><div class="meta">%s ／ %s</div><div>%s%s</div>%s</li>' % (
        prefix, s["no"], esc(clean_name(s["name"])), member_html(s["member"]), esc(where), took_html, when_html,
        app_btn(s, prefix)))


def app_link(no):
    return "../%s?spot=%s&from=seo" % (CONFIG["app_file"], no)


def app_btn(s, prefix=""):
    """一覧の各行に付ける「アプリで道案内」ボタン（そのスポットのカードが直接開く。from=seo でアプリ側に記録される）"""
    return '<div><a class="applink" href="%s%s">%s</a></div>' % (prefix, esc(app_link(s["no"])), tr("seo.navi_btn", "📍 アプリで道案内"))


def spot_li(s, prefix=""):
    a, b = area_of(s["address"])
    where = city_of(s["address"]) or b
    mark = ('<span class="mark">🏅%s</span>' % tr("list.badge_original", "独自特定")) if s.get("is_trace_original") else ""
    return '<li><a href="%s%s.html">%s</a>%s<div class="meta">%s ／ %s%s</div>%s</li>' % (
        prefix, s["no"], esc(clean_name(s["name"])), mark, member_html(s["member"]), esc(where),
        (" ／ " + esc(clean_text(s["series"]))) if s.get("series") else "", app_btn(s, prefix))


FIRST_SEEN = os.path.join(ROOT, "seo", "first_seen.json")
NEW_DAYS = 30      # 新着ページに載せる日数
NEW_MAX = 40       # 新着ページに載せる最大件数


def load_first_seen(spots, today):
    """聖地ごとに「検索用ページに初めて載った日」を記録する。
    下書きから公開に変えた日を拾うため、登録日（created_at）ではなくこの記録を使う。
    記録ファイルが無い最初の1回だけ、登録日で埋める。"""
    try:
        seen = json.load(open(FIRST_SEEN, encoding="utf-8"))
        first_run = False
    except (FileNotFoundError, ValueError):
        seen, first_run = {}, True
    for s in spots:
        k = str(s["no"])
        if k not in seen:
            seen[k] = ((s.get("created_at") or "")[:10] or today) if first_run else today
    json.dump(dict(sorted(seen.items(), key=lambda x: int(x[0]))), open(FIRST_SEEN, "w", encoding="utf-8"),
              ensure_ascii=False, indent=0)
    return seen


def build():
    url, key = read_env()
    spots = fetch(url, key, "spots?select=*&is_draft=eq.false&order=no&limit=5000")
    try:
        media = fetch(url, key, "spot_media?select=spot_id,url,media_type,source_url,sort_order&media_type=eq.photo&order=sort_order&limit=20000")
    except Exception:
        media = []
    by_id = {}
    for m in media:
        by_id.setdefault(m["spot_id"], []).append(m)

    G = CONFIG["group"]
    base = CONFIG["base_url"]
    out = os.path.join(ROOT, "spots")
    os.makedirs(os.path.join(out, "member"), exist_ok=True)
    os.makedirs(os.path.join(out, "series"), exist_ok=True)
    now = datetime.now(JST)
    today = now.strftime("%Y-%m-%d")
    seen = load_first_seen(spots, today)
    for s in spots:
        s["first_seen"] = seen[str(s["no"])]
    written = []

    series_map, member_map, area_map = {}, {}, {}
    for s in spots:
        s["name_c"] = clean_name(s["name"])
        if s.get("series"):
            series_map.setdefault(s["series"], []).append(s)
        for m in members_of(s["member"]):
            if m != "全員":
                member_map.setdefault(m, []).append(s)
        kind, label = area_of(s["address"])
        area_map.setdefault((kind, label), []).append(s)

    # 聖地ごとのページ
    for s in spots:
        no = s["no"]
        name = s["name_c"]
        mem = member_label(s["member"])
        kind, label = area_of(s["address"])
        city = city_of(s["address"]) or label
        series = clean_text(s.get("series") or "")
        sub = clean_text(s.get("sub") or "")
        closed = bool(s.get("is_closed"))
        photos = []
        if not NOT_PUBLIC_PHOTO.search((s.get("sub") or "") + (s.get("series") or "")):
            for k in ("image_url", "image_url_2", "image_url_3", "image_url_4"):
                if s.get(k) and s[k] not in photos:
                    photos.append(s[k])
            for m in by_id.get(s["id"], []):
                if m.get("url") and m["url"] not in photos and not NOT_PUBLIC_PHOTO.search(m.get("source_url") or ""):
                    photos.append(m["url"])
        photos = photos[:6]
        who = f"{G}の{mem}" if mem != "全員" else f"{G}のメンバー全員"
        title = (f"{name}（{city}）｜{G}の聖地" if mem == "全員" else f"{name}（{city}）｜{G} {mem}の聖地") + f" - {CONFIG['app_name']}"
        desc = f"{who}が訪れた聖地「{name}」（{city}）。{sub[:70]}" if sub else f"{who}が訪れた聖地「{name}」（{city}）。出典つきで紹介。"
        desc = desc[:120]
        canon = f"{base}spots/{no}.html"

        near = sorted((x for x in spots if x["no"] != no and x.get("lat") and s.get("lat")), key=lambda x: km(s, x))
        near = [x for x in near if km(s, x) <= 3][:5]
        same_series = [x for x in series_map.get(s.get("series"), []) if x["no"] != no] if s.get("series") else []

        body = [f'<h1>{esc(name)}</h1>',
                f'<p class="lead">{esc(who)}の聖地 ／ {esc(city)}{"（閉店・終了）" if closed else ""}</p>']
        if s.get("is_trace_original"):
            when, took = found_info(s)
            body.append('<div class="orig"><h2>🏅 Trace独自特定</h2><p class="note">映像や写真の背景（看板・建物・景色）から、Traceが独自に場所を割り出した聖地です。</p>'
                        + (f'<span class="took">⚡ 元の動画・投稿の公開から{esc(took)}で特定</span>' if took else "")
                        + (f'<div class="when">特定した日時：{esc(when)}</div>' if when else "")
                        + '<p class="note" style="margin-top:8px"><a href="original.html">Traceが独自に特定した聖地の一覧へ</a></p></div>')
        if photos:
            body.append('<div class="photos">' + "".join(f'<img src="{esc(p)}" alt="{esc(name)}（{esc(who)}の聖地）写真{i+1}" loading="{"eager" if i == 0 else "lazy"}">' for i, p in enumerate(photos)) + '</div>')
        body.append(f'<a class="cta" href="{esc(app_link(no))}">{esc(CONFIG["app_name"])}でこの聖地を開く<small>タップで道案内・回る順番の自動作成・巡礼記録</small></a>')
        body.append('<h2>どんな場所？</h2><dl>')
        body.append(f'<dt>訪れたメンバー</dt><dd>{esc(mem)}</dd>')
        if sub:
            body.append(f'<dt>何をした場所</dt><dd>{esc(sub)}</dd>')
        if series:
            body.append(f'<dt>企画・旅</dt><dd><a href="series/{slug(s["series"])}.html">{esc(series)}</a></dd>')
        body.append(f'<dt>種類</dt><dd>{esc(s.get("category") or "")}</dd>')
        if s.get("address"):
            body.append(f'<dt>住所</dt><dd>{esc(s["address"])}</dd>')
        if s.get("lat") and s.get("lng"):
            body.append(f'<dt>行き方</dt><dd><a class="navbtn" href="{esc(app_link(no))}">📍 {esc(CONFIG["app_name"])}で道案内</a>'
                        f'<a class="gmap" href="https://www.google.com/maps/search/?api=1&query={s["lat"]},{s["lng"]}" rel="nofollow">Googleマップ</a></dd>')
        if s.get("is_trace_original") and found_info(s)[0]:
            body.append(f'<dt>特定した日時</dt><dd>{esc(found_info(s)[0])}（Trace独自特定）</dd>')
        if s.get("source_url"):
            body.append(f'<dt>出典</dt><dd><a href="{esc(s["source_url"])}" rel="nofollow noopener">元の動画・投稿を見る</a></dd>')
        body.append('</dl>')
        if same_series:
            body.append(f'<h2>「{esc(series)}」のほかの聖地（{len(same_series)}か所）</h2><ul class="list">' + "".join(spot_li(x) for x in same_series) + '</ul>')
        if near:
            body.append('<h2>近くの聖地（3km以内）</h2><ul class="list">' + "".join(spot_li(x) for x in near) + '</ul>')
        mlinks = [m for m in members_of(s["member"]) if m in CONFIG["members"]]
        if mlinks:
            body.append('<h2>メンバー別の聖地</h2><p>' + " ／ ".join(f'<a href="member/{CONFIG["members"][m]}.html">{esc(m)}の聖地</a>' for m in mlinks) + '</p>')

        ld = [{
            "@context": "https://schema.org", "@type": "TouristAttraction", "name": name, "description": desc,
            "url": canon, **({"image": photos[:3]} if photos else {}),
            **({"address": s["address"]} if s.get("address") else {}),
            **({"geo": {"@type": "GeoCoordinates", "latitude": s["lat"], "longitude": s["lng"]}} if s.get("lat") else {}),
            "isAccessibleForFree": True,
        }, {
            "@context": "https://schema.org", "@type": "BreadcrumbList", "itemListElement": [
                {"@type": "ListItem", "position": 1, "name": f"{G}の聖地", "item": base + "spots/index.html"},
                {"@type": "ListItem", "position": 2, "name": name, "item": canon}]}]
        crumbs = [(f"{G}の聖地", "index.html"), (label, f"index.html#{slug(label)}"), (name, None)]
        open(os.path.join(out, f"{no}.html"), "w", encoding="utf-8").write(
            page(title, desc, canon, "\n".join(body), crumbs, ld, photos[0] if photos else None))
        written.append((canon, s))

    # メンバー別
    for m, lst in member_map.items():
        if m not in CONFIG["members"]:
            continue
        sl = CONFIG["members"][m]
        canon = f"{base}spots/member/{sl}.html"
        title = f"{G} {m}の聖地まとめ（{len(lst)}か所）- {CONFIG['app_name']}"
        desc = f"{G}の{m}が訪れた聖地を{len(lst)}か所、出典つきでまとめました。カフェ・お店・旅先など、アプリならタップで道案内。"
        groups = {}
        for s in lst:
            groups.setdefault(area_of(s["address"])[1], []).append(s)
        body = [f"<h1>{esc(G)} {esc(m)}の聖地まとめ</h1>", f'<p class="lead">{esc(m)}が訪れた場所 {len(lst)}か所（全員での訪問は<a href="../index.html">一覧</a>へ）</p>',
                f'<a class="cta" href="../../{esc(CONFIG["app_file"])}?from=seo">{esc(CONFIG["app_name"])}で{esc(m)}の聖地を巡る<small>タップで道案内・回る順番の自動作成</small></a>']
        for area, items in sorted(groups.items(), key=lambda x: -len(x[1])):
            body.append(f"<h2>{esc(area)}（{len(items)}）</h2><ul class=\"list\">" + "".join(spot_li(x, "../") for x in items) + "</ul>")
        ld = [{"@context": "https://schema.org", "@type": "ItemList", "name": f"{G} {m}の聖地",
               "itemListElement": [{"@type": "ListItem", "position": i + 1, "url": f"{base}spots/{x['no']}.html", "name": x["name_c"]} for i, x in enumerate(lst)]}]
        open(os.path.join(out, "member", f"{sl}.html"), "w", encoding="utf-8").write(
            page(title, desc, canon, "\n".join(body), [(f"{G}の聖地", "../index.html"), (f"{m}の聖地", None)], ld, prefix="../"))
        written.append((canon, None))

    # シリーズ別
    for sr, lst in series_map.items():
        sl = slug(sr)
        name = clean_text(sr)
        canon = f"{base}spots/series/{sl}.html"
        title = f"{name}の聖地{len(lst)}か所｜{G} - {CONFIG['app_name']}"
        desc = f"{G}の「{name}」で訪れた場所を{len(lst)}か所、出典つきでまとめました。アプリなら回る順番も自動で作れます。"
        body = [f"<h1>{esc(name)}の聖地 {len(lst)}か所</h1>", f'<p class="lead">{esc(G)}「{esc(name)}」で訪れた場所の一覧</p>',
                f'<a class="cta" href="../../{esc(CONFIG["app_file"])}?spot={lst[0]["no"]}&from=seo">{esc(CONFIG["app_name"])}でこの旅の聖地を巡る<small>行きたい聖地を選ぶと、回る順番を自動で作れます</small></a>',
                '<ul class="list">' + "".join(spot_li(x, "../") for x in lst) + "</ul>"]
        ld = [{"@context": "https://schema.org", "@type": "ItemList", "name": f"{name}の聖地",
               "itemListElement": [{"@type": "ListItem", "position": i + 1, "url": f"{base}spots/{x['no']}.html", "name": x["name_c"]} for i, x in enumerate(lst)]}]
        open(os.path.join(out, "series", f"{sl}.html"), "w", encoding="utf-8").write(
            page(title, desc, canon, "\n".join(body), [(f"{G}の聖地", "../index.html"), (name, None)], ld, prefix="../"))
        written.append((canon, None))

    # Trace独自特定の聖地
    origs = sorted((x for x in spots if x.get("is_trace_original")),
                   key=lambda x: (x.get("identified_at") or x.get("created_at") or ""), reverse=True)
    if origs:
        canon = f"{base}spots/original.html"
        title = f"Traceが独自に特定した{G}の聖地（{len(origs)}か所）- {CONFIG['app_name']}"
        desc = f"映像や写真の背景から、Traceが独自に場所を割り出した{G}の聖地{len(origs)}か所。元の動画・投稿の公開から特定までの時間つき。"
        body = [f"<h1>🏅 Traceが独自に特定した聖地</h1>",
                f'<p class="lead">{esc(G)}の映像や写真に映った看板・建物・景色から、Traceが独自に場所を割り出した聖地です。全{len(origs)}か所。特定した日時と、元の動画・投稿が公開されてから特定するまでの時間を載せています。</p>',
                f'<a class="cta" href="../{esc(CONFIG["app_file"])}?from=seo">{esc(CONFIG["app_name"])}を開く<small>タップで道案内・回る順番の自動作成・巡礼記録</small></a>',
                '<div class="orig"><ul class="list">' + "".join(orig_li(x) for x in origs) + "</ul></div>",
                '<p><a href="index.html">すべての聖地の一覧へ</a></p>']
        ld = [{"@context": "https://schema.org", "@type": "ItemList", "name": f"Traceが独自に特定した{G}の聖地",
               "itemListElement": [{"@type": "ListItem", "position": i + 1, "url": f"{base}spots/{x['no']}.html", "name": x["name_c"]} for i, x in enumerate(origs)]}]
        open(os.path.join(out, "original.html"), "w", encoding="utf-8").write(
            page(title, desc, canon, "\n".join(body), [(f"{G}の聖地", "index.html"), ("Trace独自特定", None)], ld))
        written.append((canon, None))

    # 新着の聖地
    limit_day = (now - timedelta(days=NEW_DAYS)).strftime("%Y-%m-%d")
    fresh = sorted((x for x in spots if x["first_seen"] >= limit_day), key=lambda x: (x["first_seen"], x["no"]), reverse=True)[:NEW_MAX]
    if len(fresh) < 10:  # 少ない時期でも空にならないよう、新しい順に10件は出す
        fresh = sorted(spots, key=lambda x: (x["first_seen"], x["no"]), reverse=True)[:10]
    canon = f"{base}spots/new.html"
    title = f"{G}の新着聖地（最終更新 {now:%-m月%-d日}）- {CONFIG['app_name']}"
    desc = f"{G}の聖地に新しく加わった場所を新しい順に紹介。最新は「{fresh[0]['name_c']}」。毎日自動で更新しています。" if fresh else f"{G}の新着聖地"
    body = [f"<h1>{esc(G)}の新着聖地</h1>",
            f'<p class="lead">Traceに新しく加わった聖地を、新しい順に並べています。毎日自動で更新（最終更新 {now:%Y年%-m月%-d日}）</p>',
            f'<a class="cta" href="../{esc(CONFIG["app_file"])}?from=seo">{esc(CONFIG["app_name"])}を開く<small>タップで道案内・回る順番の自動作成・巡礼記録</small></a>']
    by_day = {}
    for x in fresh:
        by_day.setdefault(x["first_seen"], []).append(x)
    for d, items in sorted(by_day.items(), reverse=True):
        dt = datetime.strptime(d, "%Y-%m-%d")
        body.append(f"<h2>{dt:%Y年%-m月%-d日}に追加（{len(items)}）</h2><ul class=\"list\">" + "".join(spot_li(x) for x in items) + "</ul>")
    body.append('<p><a href="index.html">すべての聖地の一覧へ</a></p>')
    ld = [{"@context": "https://schema.org", "@type": "ItemList", "name": f"{G}の新着聖地",
           "itemListElement": [{"@type": "ListItem", "position": i + 1, "url": f"{base}spots/{x['no']}.html", "name": x["name_c"]} for i, x in enumerate(fresh)]}]
    open(os.path.join(out, "new.html"), "w", encoding="utf-8").write(
        page(title, desc, canon, "\n".join(body), [(f"{G}の聖地", "index.html"), ("新着", None)], ld))
    written.append((canon, None))

    # 一覧（入口）
    canon = f"{base}spots/index.html"
    jp = sum(len(v) for (k, _), v in area_map.items() if k == "日本")
    title = f"{G}の聖地巡礼まとめ（全{len(spots)}か所）- {CONFIG['app_name']}"
    desc = f"{G}のメンバーが訪れた聖地を全{len(spots)}か所（日本{jp}か所）、出典つきでまとめた一覧。メンバー別・旅別・地域別に探せて、アプリならタップで道案内。"
    ab = len(spots) - jp
    body = [f"<h1>{tr('list.title', G + 'の聖地巡礼まとめ')}</h1>",
            f'<p class="lead">{tr("list.lead", "メンバーが実際に訪れた場所")}<span class="p-ja" data-en=": " data-zh="：">　</span>{tr("seo.count_total", f"全{len(spots)}か所（日本{jp}か所・海外{ab}か所）。", n=len(spots), jp=jp, ab=ab)}<span class="p-ja" data-en=" " data-zh=""></span>{tr("list.all_sourced", "すべて出典つき")}<span class="p-ja" data-en=". " data-zh="。">。</span>{tr("list.last_updated", "最終更新")} {now:%Y/%-m/%-d}</p>',
            f'<a class="cta" href="../{esc(CONFIG["app_file"])}?from=seo">{tr("seo.open_app", CONFIG["app_name"] + "を開く", app=CONFIG["app_name"])}<small>{tr("list.app_pitch", "タップで道案内・回る順番の自動作成・巡礼記録")}</small></a>',
            ('<div class="orig"><h2>%s</h2><p class="note">%s</p><ul class="list">' % (
                tr("seo.orig_heading", "🏅 Traceが独自に特定した聖地（%dか所）" % len(origs), n=len(origs)),
                tr("seo.orig_note", "映像や写真の背景から、Traceが独自に場所を割り出しました。元の動画・投稿の公開から特定までの時間つき。"))
             + "".join(orig_li(x) for x in origs[:5]) + '</ul><p><a href="original.html">%s</a></p></div>' % tr("seo.orig_more", "独自に特定した聖地をすべて見る")) if origs else "",
            f"<h2>{tr('list.new_spots', '新着の聖地')}</h2><ul class=\"list\">" + "".join(spot_li(x) for x in fresh[:5]) + '</ul><p><a href="new.html">%s</a></p>' % tr("list.new_more", "新着の聖地をもっと見る"),
            f"<h2>{tr('list.by_member', 'メンバー別')}</h2><div class=\"grid\">" + "".join(
                f'<a href="member/{CONFIG["members"][m]}.html">{tr(MEMBER_KEYS[m], m)}<div class="meta">{tr("unit.places", str(len(member_map.get(m, []))) + "か所", n=len(member_map.get(m, [])))}</div></a>'
                for m in CONFIG["members"] if member_map.get(m)) + "</div>",
            f"<h2>{tr('list.by_series', '企画・旅別')}</h2><div class=\"grid\">" + "".join(
                f'<a href="series/{slug(sr)}.html">{esc(clean_text(sr))}<div class="meta">{tr("unit.places", str(len(v)) + "か所", n=len(v))}</div></a>'
                for sr, v in sorted(series_map.items(), key=lambda x: -len(x[1]))) + "</div>"]
    for (kind, label), items in sorted(area_map.items(), key=lambda x: (x[0][0] != "日本", -len(x[1]))):
        body.append(f'<h2 id="{slug(label)}">{region_html(label)}（{len(items)}）</h2><ul class="list">' + "".join(spot_li(x) for x in items) + "</ul>")
    ld = [{"@context": "https://schema.org", "@type": "CollectionPage", "name": f"{G}の聖地巡礼まとめ", "url": canon, "description": desc}]
    tk = ("seo.page_title", {"group": G, "n": len(spots), "app": CONFIG["app_name"]})
    open(os.path.join(out, "index.html"), "w", encoding="utf-8").write(page(title, desc, canon, "\n".join(body), [(f"{G}の聖地", None)], ld, i18n=CONFIG.get("i18n_live", False), title_i18n=tk))
    if not CONFIG.get("i18n_live", False):
        test = page(title, desc, canon, "\n".join(body), [(f"{G}の聖地", None)], ld, i18n=True, title_i18n=tk)
        test = test.replace("<head>", '<head><meta name="robots" content="noindex,nofollow">', 1)
        open(os.path.join(out, "index-i18n-test.html"), "w", encoding="utf-8").write(test)
    written.append((canon, None))

    # 消えた（非公開になった）聖地のページを片づける
    keep = {f"{s['no']}.html" for s in spots} | {"index.html", "new.html", "original.html", "index-i18n-test.html"}
    for f in os.listdir(out):
        if f.endswith(".html") and f not in keep:
            os.remove(os.path.join(out, f))
    for sub_dir, names in (("member", {f"{CONFIG['members'][m]}.html" for m in member_map if m in CONFIG["members"]}),
                           ("series", {f"{slug(sr)}.html" for sr in series_map})):
        for f in os.listdir(os.path.join(out, sub_dir)):
            if f not in names:
                os.remove(os.path.join(out, sub_dir, f))

    # サイトマップ
    urls = [f"<url><loc>{base}{CONFIG['app_file']}</loc><lastmod>{today}</lastmod></url>"]
    faq = os.path.join(ROOT, "trace-h2h-faq.html")
    if os.path.exists(faq):
        urls.append(f"<url><loc>{base}trace-h2h-faq.html</loc></url>")
    for loc, s in written:
        lm = s["first_seen"] if s else today
        urls.append(f"<url><loc>{esc(loc)}</loc><lastmod>{lm or today}</lastmod></url>")
    open(os.path.join(ROOT, "sitemap.xml"), "w", encoding="utf-8").write(
        '<?xml version="1.0" encoding="UTF-8"?>\n<urlset xmlns="http://www.sitemaps.org/schemas/sitemap/0.9">\n' + "\n".join(urls) + "\n</urlset>\n")

    print(f"spots={len(spots)} members={len([m for m in member_map if m in CONFIG['members']])} series={len(series_map)} pages={len(written)}")


if __name__ == "__main__":
    try:
        build()
    except Exception as e:
        print("build failed:", e, file=sys.stderr)
        raise
