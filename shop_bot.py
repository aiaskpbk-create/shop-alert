"""해외 편집샵 할인 알림봇 (Sneaker Politics · Extra Butter · CNCPTS) — 텔레그램

토큰을 쓰지 않는 결정론적 스크립트입니다. 세 가지 일을 합니다.
  events : 사이트 상단 배너·프로모 문구에서 새 할인 문구 감지 + 편집샵 할인 메일 감지
  sp     : Sneaker Politics 상품 추적 (신상품·세일 신규·할인율 변경, 품절 제외) → 요약 + 엑셀
  mail   : Gmail 세일 메일에 '세일' 라벨 붙이고 요약

사용:  python shop_bot.py            (세 가지 모두)
       python shop_bot.py events sp  (일부만)

환경변수
  TELEGRAM_BOT_TOKEN (필수), TELEGRAM_CHAT_ID (선택 — 없으면 봇 대화에서 찾아 state/chat.json에 저장)
  GMAIL_ADDRESS, GMAIL_APP_PASSWORD (메일 기능용 — 없으면 메일 기능만 건너뜀)
  DRY_RUN=1  보내지 않고 화면에만 출력 (기록도 저장 안 함)
"""
from __future__ import annotations

import base64
import hashlib
import email
import html
import imaplib
import io
import json
import os
import re
import sys
import time
import unicodedata
from datetime import datetime, timedelta, timezone
from email.header import decode_header, make_header
from email.utils import parseaddr, parsedate_to_datetime
from pathlib import Path

import requests
from bs4 import BeautifulSoup

import shop_config as C

KST = timezone(timedelta(hours=9))
ROOT = Path(__file__).parent
STATE = ROOT / "state"
UA = ("Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
      "(KHTML, like Gecko) Chrome/131.0 Safari/537.36")
DRY = os.environ.get("DRY_RUN") == "1"

session = requests.Session()
session.headers.update({"User-Agent": UA, "Accept-Language": "en-US,en;q=0.9"})


def now_kst() -> datetime:
    return datetime.now(KST)


def clean(s: str) -> str:
    return re.sub(r"\s+", " ", s or "").strip()


def esc(s) -> str:
    return html.escape(str(s))


# ================================================================ 상태 파일
def load(name: str, default):
    p = STATE / name
    return json.loads(p.read_text(encoding="utf-8")) if p.exists() else default


def save(name: str, data):
    if DRY:
        return
    STATE.mkdir(exist_ok=True)
    (STATE / name).write_text(json.dumps(data, ensure_ascii=False, indent=1, sort_keys=True), encoding="utf-8")


# ================================================================ HTTP
def fetch(url: str, as_json=False):
    last = None
    for attempt in range(3):
        try:
            r = session.get(url, timeout=30)
            if r.status_code in (429, 503):
                # 너무 자주 요청했다는 뜻 → 사이트가 알려준 시간(없으면 30·60초)만큼 쉬고 다시
                wait = r.headers.get("Retry-After", "")
                wait = min(int(wait), 120) if wait.isdigit() else 30 * (attempt + 1)
                last = requests.HTTPError(f"HTTP {r.status_code}")
                print(f"  {r.status_code} 응답 — {wait}초 쉬고 다시 요청")
                time.sleep(wait)
                continue
            r.raise_for_status()
            return r.json() if as_json else r.text
        except (requests.RequestException, ValueError) as e:
            last = e
            time.sleep(5 * (attempt + 1))
    raise last


# ================================================================ 텔레그램
class Telegram:
    def __init__(self):
        self.token = os.environ.get("TELEGRAM_BOT_TOKEN", "")
        cid = os.environ.get("TELEGRAM_CHAT_ID") or load("chat.json", {}).get("chat_id")
        self.chat_id = str(cid or "")
        if DRY:
            return
        if not self.token:
            raise RuntimeError("TELEGRAM_BOT_TOKEN이 없습니다. 저장소 Settings → Secrets에 등록하세요.")
        if not self.chat_id:
            self.chat_id = self._find_chat_id()

    def _find_chat_id(self) -> str:
        """봇에게 메시지를 보낸 사람의 채팅 ID를 찾아 state/chat.json에 저장."""
        r = requests.get(f"https://api.telegram.org/bot{self.token}/getUpdates", timeout=30).json()
        if not r.get("ok"):
            raise RuntimeError(f"Telegram getUpdates 실패: {r.get('description')}")
        for upd in reversed(r["result"]):
            chat = (upd.get("message") or {}).get("chat") or {}
            if chat.get("type") == "private":
                save("chat.json", {"chat_id": str(chat["id"])})   # .gitignore 대상 — 저장소에는 올라가지 않음
                print("채팅 ID를 찾았습니다. (공개 로그라 번호는 표시하지 않음 — TELEGRAM_CHAT_ID 시크릿 등록 권장)")
                return str(chat["id"])
        raise RuntimeError("채팅 ID를 찾지 못했습니다. 텔레그램에서 편집샵 봇에게 아무 메시지나 보낸 뒤 다시 실행하세요.")

    def _call(self, method, data, files=None):
        r = requests.post(f"https://api.telegram.org/bot{self.token}/{method}", data=data, files=files, timeout=60)
        body = r.json()
        if not body.get("ok"):
            raise RuntimeError(f"Telegram {method} 실패: {body.get('description')}")

    def text(self, msg: str):
        for chunk in split_message(msg):
            if DRY:
                print("-" * 40 + "\n" + chunk)
                continue
            self._call("sendMessage", {"chat_id": self.chat_id, "text": chunk, "parse_mode": "HTML",
                                       "disable_web_page_preview": "true"})
            time.sleep(1)

    def document(self, filename: str, content: bytes, caption: str = ""):
        if DRY:
            print(f"[파일] {filename} ({len(content)} bytes) {caption}")
            return
        self._call("sendDocument", {"chat_id": self.chat_id, "caption": caption[:1000], "parse_mode": "HTML"},
                   files={"document": (filename, content)})


def split_message(msg: str, limit: int = 3800) -> list[str]:
    out, cur = [], ""
    for line in msg.split("\n"):
        if len(cur) + len(line) + 1 > limit and cur:
            out.append(cur)
            cur = ""
        cur += (("\n" if cur else "") + line)
    if cur:
        out.append(cur)
    return out


def _ts(dt: datetime) -> str:
    return dt.isoformat(timespec="seconds")


def is_due(state: dict, key: str, now: datetime | None = None) -> bool:
    """재시도 대기 중인 작업이면 10분이 지났을 때만 True. 대기 중이 아니면 항상 True."""
    r = state.get("retry", {}).get(key)
    return not r or (now or now_kst()) >= datetime.fromisoformat(r["next"])


def track_failure(state: dict, key: str, ok: bool, err: str, tg: Telegram, retry=None, now: datetime | None = None):
    """실패하면 RETRY_WAIT(10분) 뒤 다음 실행에서 다시 시도. 첫 시도 포함 RETRY_ROUNDS(3)번 모두 실패하면 즉시 경고.
    경고 뒤에는 정상으로 돌아올 때까지 같은 경고를 반복하지 않고, 복구되면 한 번 알려줌."""
    now = now or now_kst()
    retries = state.setdefault("retry", {})
    alerted = state.setdefault("alerted", {})
    fails = state.setdefault("fail", {})
    if ok:
        retries.pop(key, None)
        fails[key] = 0
        if alerted.pop(key, None):
            tg.text(f"✅ <b>{esc(key)}</b> 다시 정상으로 읽고 있습니다.")
        return
    print(f"[오류] {key}: {err}")
    r = retries.setdefault(key, {"n": 0})
    r["n"] += 1
    r["err"] = str(err)[:300]
    if r["n"] < C.RETRY_ROUNDS:
        r["next"] = _ts(now + timedelta(seconds=C.RETRY_WAIT - 60))   # 5분 간격 실행의 지연을 감안해 1분 여유
        print(f"  → 10분 뒤 {r['n'] + 1}번째 시도")
        return
    retries.pop(key, None)
    fails[key] = fails.get(key, 0) + 1
    if not alerted.get(key):
        alerted[key] = True
        tg.text(f"⚠️ <b>{esc(key)}</b>을(를) {C.RETRY_WAIT // 60}분 간격으로 {C.RETRY_ROUNDS}번 시도했지만 읽지 못했습니다.\n"
                f"사유: {esc(r['err'])}\n사이트 구조가 바뀌었거나 접속이 막혔을 수 있습니다. 이 메시지를 Claude에게 보여주세요.\n"
                f"(정상으로 돌아오면 다시 알려드립니다)")


# ================================================================ 1-a. 사이트 배너 할인 문구
def banner_texts(page_html: str) -> list[str]:
    """배너 영역의 글자·aria-label·alt 중 할인 관련 문구만 골라 정리."""
    soup = BeautifulSoup(page_html, "html.parser")
    for t in soup(["script", "style", "noscript", "svg", "nav", "footer"]):
        t.decompose()
    # 상품 카드·메뉴·필터 등은 통째로 제거
    for el in soup.find_all(True):
        if getattr(el, "decomposed", False):
            continue
        names = [el.get("id") or ""] + list(el.get("class") or [])
        parts = {p.lower() for n in names for p in re.split(r"[-_]+", n) if p}
        if parts & C.IGNORE_PARTS:
            el.decompose()
    hint = re.compile("|".join(C.BANNER_HINTS), re.I)
    found: set[str] = set()

    def add(text: str):
        for part in re.split(r"\s{2,}|\n|\|", text or ""):
            part = clean(part)
            if (len(part.split()) >= C.MIN_WORDS and len(part) <= 200 and C.DISCOUNT_RE.search(part)):
                found.add(part)

    for el in soup.find_all(True):
        attrs = " ".join([el.get("id", "")] + list(el.get("class", [])))
        if not hint.search(attrs):
            continue
        add(el.get_text("\n"))
        for sub in [el] + el.find_all(True):
            for a in ("aria-label", "alt", "title"):
                if sub.get(a):
                    add(sub.get(a))
    # 반복되는 마퀴(같은 문구 여러 번) 정리 및 긴 문장이 짧은 문장을 포함하면 짧은 것만 남김
    items = sorted(found, key=len)
    result: list[str] = []
    for s in items:
        if not any(r.upper() in s.upper() for r in result):
            result.append(s)
    return sorted(result)


def run_site_events(tg: Telegram, state: dict, alerts: list[str]):
    for name, url in C.EVENT_PAGES:
        if is_due(state, name):
            site_page(name, url, tg, state, alerts)


def site_page(name: str, url: str, tg: Telegram, state: dict, alerts: list[str]):
    pages = state.setdefault("pages", {})
    try:
        texts = banner_texts(fetch(url))
        track_failure(state, name, True, "", tg)
    except Exception as e:  # noqa: BLE001
        track_failure(state, name, False, str(e), tg)
        return
    if True:  # (재시도 구조로 바꾸며 남은 들여쓰기)
        first = url not in pages
        before = {t.upper() for t in pages.get(url, [])}
        new = [t for t in texts if t.upper() not in before]
        pages[url] = texts
        print(f"{name}: 할인 문구 {len(texts)}개, 새 문구 {len(new) if not first else '(기준 저장)'}")
        if first:
            state.setdefault("baseline_note", []).append(
                f"• <b>{esc(name)}</b>: " + (" / ".join(esc(t) for t in texts) if texts else "할인 문구 없음"))
        elif new:
            alerts.append(f"🔥 <b>[{esc(name)}] 새 할인 문구</b>\n" + "\n".join(f"  • {esc(t)}" for t in new)
                          + f"\n  <a href=\"{esc(url)}\">사이트 열기</a>")


# ================================================================ Gmail IMAP
def imap_utf7(s: str) -> str:
    """IMAP 폴더(라벨) 이름용 modified UTF-7 (RFC 3501)."""
    out, buf = [], ""

    def flush():
        nonlocal buf
        if buf:
            b = base64.b64encode(buf.encode("utf-16-be")).decode().rstrip("=").replace("/", ",")
            out.append(f"&{b}-")
            buf = ""

    for ch in s:
        if 0x20 <= ord(ch) <= 0x7E:
            flush()
            out.append("&-" if ch == "&" else ch)
        else:
            buf += ch
    flush()
    return "".join(out)


def dec(v) -> str:
    try:
        return clean(str(make_header(decode_header(v or ""))))
    except Exception:  # noqa: BLE001
        return clean(v or "")


def mail_text(msg: email.message.Message) -> str:
    """본문을 일반 텍스트로 (HTML이면 글자만)."""
    plain, htmls = [], []
    for part in msg.walk():
        ctype = part.get_content_type()
        if part.get_content_maintype() == "multipart" or part.get_filename():
            continue
        try:
            payload = part.get_payload(decode=True) or b""
            text = payload.decode(part.get_content_charset() or "utf-8", errors="replace")
        except Exception:  # noqa: BLE001
            continue
        (plain if ctype == "text/plain" else htmls if ctype == "text/html" else []).append(text)
    if plain:
        return clean(" ".join(plain))
    return clean(BeautifulSoup(" ".join(htmls), "html.parser").get_text(" "))


def find_code(text: str) -> str:
    m = re.search(r"(?:promo\s*code|discount\s*code|coupon\s*code|\bcode|코드)\s*[:：]?\s*[\"“'‘]?([A-Z0-9][A-Z0-9_-]{3,19})\b",
                  text, re.I)
    if not m:
        return ""
    code = m.group(1)
    return code if any(c.isdigit() for c in code) or code.isupper() else ""


def find_pct(text: str) -> str:
    nums = [int(n) for n in re.findall(r"(\d{1,2})\s*%", text) if 5 <= int(n) <= 90]
    return f"{max(nums)}%" if nums else ""


class Gmail:
    def __init__(self):
        self.user = os.environ.get("GMAIL_ADDRESS", "")
        pw = os.environ.get("GMAIL_APP_PASSWORD", "").replace(" ", "")
        if not (self.user and pw):
            raise RuntimeError("GMAIL_ADDRESS / GMAIL_APP_PASSWORD가 없어 메일 기능을 건너뜁니다.")
        self.M = imaplib.IMAP4_SSL("imap.gmail.com", 993)
        self.M.login(self.user, pw)
        typ, folders = self.M.list()
        allmail = None
        for line in folders or []:
            s = line.decode(errors="replace")
            if "\\All" in s:
                allmail = s.rsplit(' "/" ', 1)[-1].strip()
        if not allmail:
            raise RuntimeError("전체보관함(\\All) 폴더를 찾지 못했습니다.")
        typ, _ = self.M.select(allmail, readonly=False)
        if typ != "OK":
            raise RuntimeError(f"폴더 선택 실패: {allmail}")

    def search(self, query: str) -> list[bytes]:
        self.M.literal = query.encode("utf-8")
        typ, data = self.M.uid("SEARCH", "CHARSET", "UTF-8", "X-GM-RAW")
        if typ != "OK":
            raise RuntimeError(f"메일 검색 실패: {data}")
        return data[0].split() if data and data[0] else []

    def fetch(self, uid: bytes) -> tuple[str, email.message.Message]:
        """(Gmail 메시지 ID, 메시지) — PEEK이라 읽음 처리되지 않음."""
        typ, data = self.M.uid("FETCH", uid, "(X-GM-MSGID BODY.PEEK[])")
        if typ != "OK" or not data or not isinstance(data[0], tuple):
            raise RuntimeError(f"메일 가져오기 실패: {uid}")
        meta = data[0][0].decode(errors="replace")
        m = re.search(r"X-GM-MSGID (\d+)", meta)
        return (m.group(1) if m else uid.decode()), email.message_from_bytes(data[0][1])

    def add_label(self, uid: bytes, label: str):
        """Gmail에서는 라벨 폴더로 COPY하면 그 라벨이 붙음 (원래 위치·읽음 상태는 그대로)."""
        name = '"' + imap_utf7(label) + '"'
        typ, data = self.M.uid("COPY", uid, name)
        if typ != "OK":
            self.M.create(name)
            typ, data = self.M.uid("COPY", uid, name)
            if typ != "OK":
                raise RuntimeError(f"라벨 추가 실패: {data}")

    def close(self):
        try:
            self.M.logout()
        except Exception:  # noqa: BLE001
            pass


def mail_summary(msg: email.message.Message) -> dict:
    subject = dec(msg.get("Subject"))
    name, addr = parseaddr(dec(msg.get("From")))
    body = mail_text(msg)
    to_all = " ".join(dec(msg.get(h, "")) for h in ("To", "Delivered-To", "X-Forwarded-For", "X-Original-To"))
    try:
        when = parsedate_to_datetime(msg.get("Date")).astimezone(KST).strftime("%m/%d %H:%M")
    except Exception:  # noqa: BLE001
        when = ""
    return {"subject": subject, "sender": name or addr, "addr": addr.lower(), "body": body,
            "code": find_code(f"{subject} {body}"), "pct": find_pct(subject) or find_pct(body[:3000]),
            "gold": bool(C.GOLD_ACCOUNT) and (C.GOLD_ACCOUNT.lower() in to_all.lower()
                                              or C.GOLD_ACCOUNT.lower() in body[:2000].lower()),
            "when": when}


def mail_key(msgid: str) -> str:
    return hashlib.sha256(str(msgid).encode()).hexdigest()[:16]


def run_shop_mail(tg: Telegram, state: dict, gm: Gmail) -> list[str]:
    """편집샵 발신 메일 중 코드·추가할인·회원 할인 내용이 있는 새 메일."""
    seen = state.setdefault("mails", {})
    alerts = []
    for uid in gm.search(C.SHOP_MAIL_QUERY):
        msgid, msg = gm.fetch(uid)
        key = mail_key(msgid)   # 공개 저장소라 메일 ID 대신 해시만 저장
        if key in seen:
            continue
        info = mail_summary(msg)
        seen[key] = now_kst().strftime("%Y-%m-%d")
        if not C.SHOP_MAIL_EVENT_RE.search(info["subject"] + " " + info["body"][:1500]):
            continue
        site = next((n for k, n in (("sneakerpolitics", "Sneaker Politics"), ("extrabutter", "Extra Butter"),
                                    ("cncpts", "CNCPTS"), ("bdgastore", "Bodega"), ("notre", "Notre"),
                                    ("kith", "Kith")) if k in info["addr"]), info["sender"])
        line = [f"📧 <b>[{esc(site)}] 할인 메일</b>" + (" · 골드티어 계정 수신" if info["gold"] else ""),
                f"  제목: {esc(info['subject'])}"]
        if info["code"]:
            line.append(f"  코드: <code>{esc(info['code'])}</code>")
        if info["pct"]:
            line.append(f"  할인율 언급: {esc(info['pct'])}")
        line.append(f"  수신: {esc(info['when'])} KST · 조건·마감은 메일 본문에서 확인")
        alerts.append("\n".join(line))
    cutoff = (now_kst() - timedelta(days=30)).strftime("%Y-%m-%d")
    state["mails"] = {k: v for k, v in seen.items() if v >= cutoff}
    return alerts


def run_sale_mail(tg: Telegram, gm: Gmail):
    """세일 메일에 '세일' 라벨 붙이고 요약 (보관·삭제·읽음 처리 등 다른 변경 없음)."""
    picked, skipped = [], 0
    for uid in gm.search(C.SALE_MAIL_QUERY):
        _, msg = gm.fetch(uid)
        info = mail_summary(msg)
        subj = info["subject"]
        own = info["addr"] == gm.user.lower()   # 내가 나에게 보낸 메일(예전 알림 메일 등)은 제외
        if own or not C.SALE_INCLUDE_RE.search(subj) or C.SALE_EXCLUDE_RE.search(subj):
            skipped += 1
            continue
        if not DRY:
            gm.add_label(uid, C.SALE_LABEL)
        picked.append(info)
    print(f"세일 메일: 라벨 {len(picked)}건, 제외 {skipped}건")
    if not picked:
        return
    groups: dict[str, list[dict]] = {}
    for i in picked:
        groups.setdefault(i["sender"], []).append(i)
    lines = [f"🏷️ <b>새 세일 메일 {len(picked)}건</b> ('{C.SALE_LABEL}' 라벨로 정리됨)"]
    for sender, items in sorted(groups.items()):
        lines.append(f"\n<b>{esc(sender)}</b>")
        for i in items:
            extra = " | ".join(x for x in (i["pct"] and f"할인 {i['pct']}", i["code"] and f"코드 {i['code']}") if x)
            lines.append(f"  • {esc(i['subject'])}" + (f"\n    {esc(extra)}" if extra else ""))
    lines.append("\n조건·마감일은 메일 본문에서 확인하세요.")
    tg.text("\n".join(lines))


# ================================================================ 2. 숍별 상품 추적 (신상품·세일 신규·할인율 변경)
def norm(s: str) -> str:
    """브랜드 이름 비교용: 악센트·기호·대소문자 무시 ('Arc`teryx' == "Arc'teryx", 'Stüssy' == 'Stussy')."""
    s = unicodedata.normalize("NFKD", s or "").encode("ascii", "ignore").decode().lower().replace("&", "and")
    return re.sub(r"[^a-z0-9]", "", s)


def brand_keys(brands) -> set[str]:
    """관심 브랜드 + 별칭을 정규화한 집합."""
    keys = set()
    for b in brands or []:
        keys.add(norm(b))
        for a in C.BRAND_ALIASES.get(norm(b), []):
            keys.add(norm(a))
    return keys


def brand_match(vendor: str, keys: set[str]) -> bool:
    """관심 브랜드인지: 표기 그대로, 또는 'A x B' 협업이면 A나 B가 관심 브랜드."""
    if norm(vendor) in keys:
        return True
    parts = re.split(r"\s+x\s+|\s+×\s+", vendor or "", flags=re.I)
    return len(parts) > 1 and any(norm(part) in keys for part in parts)


def excluded_product(p: dict) -> bool:
    """관심 없는 종류(선글라스 등) — 상품 종류·제목·태그로 판단."""
    tags = p.get("tags") or []
    text = " ".join([p.get("product_type") or "", p.get("title") or "",
                     " ".join(tags) if isinstance(tags, list) else str(tags)])
    return bool(C.EXCLUDE_PRODUCT_RE.search(text))


def slug(name: str) -> str:
    return re.sub(r"[^a-z0-9]+", "-", name.lower()).strip("-")


def summarize(p: dict) -> dict:
    """판매 중인 사이즈 기준 최저가·정가·할인율."""
    avail = [v for v in p.get("variants", []) if v.get("available")]
    sizes = [v.get("option1") or v.get("title") for v in avail]
    if not avail:
        return {"available": False, "price": None, "cmp": None, "pct": 0, "sizes": []}
    v = min(avail, key=lambda x: float(x.get("price") or 0))
    price = float(v.get("price") or 0)
    cmp = float(v.get("compare_at_price") or 0)
    cmp = cmp if cmp > price else None
    pct = round((cmp - price) / cmp * 100) if cmp else 0
    return {"available": True, "price": price, "cmp": cmp, "pct": pct, "sizes": sizes}


sp_summarize = summarize  # 이전 이름 호환


def diff_products(products: list[dict], prev: dict, today: str, brands=None, base: str = C.SP_BASE,
                  shop: str = "", quiet_brands=None) -> tuple[list[dict], dict]:
    """prev: {id: [price, cmp, pct, last_seen]} → (알릴 변경, 새 상태)
    상태는 모든 상품을 기록하고(나중에 관심 브랜드를 추가해도 기존 상품이 '신상품'으로 쏟아지지 않게),
    알림은 관심 브랜드만."""
    want = brand_keys(brands)
    quiet = brand_keys(quiet_brands)   # 이번에 새로 추가한 관심 브랜드: 기존 상품을 '신상품'으로 쏟아내지 않음
    changes, new_state = [], {}
    for p in products:
        pid = str(p["id"])
        s = summarize(p)
        old = prev.get(pid)
        list_price = min((float(v.get("price") or 0) for v in p.get("variants", [])), default=None)
        new_state[pid] = [s["price"], s["cmp"], s["pct"], today, list_price]
        if not s["available"]:
            continue
        if want and not brand_match(p.get("vendor") or "", want):
            continue
        if excluded_product(p):
            continue
        row = {"shop": shop, "brand": p.get("vendor", ""), "title": p.get("title", ""), "price": s["price"],
               "cmp": s["cmp"], "pct": s["pct"], "sizes": s["sizes"],
               "link": f"{base}/products/{p.get('handle', '')}", "before": ""}
        if old is None:
            if quiet and brand_match(p.get("vendor") or "", quiet):
                continue
            row["kind"] = "신상품"
        elif old[0] is None:
            row["kind"] = "재입고"
            row["before"] = "품절"
        elif not old[1] and s["cmp"]:
            row["kind"] = "세일 신규"
            row["before"] = f"${old[0]:.2f}" if old[0] else ""
        elif old[1] and s["cmp"] and abs((old[2] or 0) - s["pct"]) >= 1:
            row["kind"] = "할인율 변경"
            row["before"] = f"{old[2]}%"
        elif len(old) > 4 and old[4] and list_price and list_price < old[4] * 0.99:
            # 사이즈별 재고와 무관한 '모든 사이즈 중 최저가'로 비교 (재고 변동을 가격 인하로 오인하지 않게)
            row["kind"] = "가격 인하"
            row["before"] = f"${old[4]:.2f}"
        else:
            continue
        changes.append(row)
    # 이번에 안 보인 상품은 30일간 기록 유지 (일시 비공개 후 재등장 시 신상품으로 오인 방지)
    cutoff = (now_kst() - timedelta(days=30)).strftime("%Y-%m-%d")
    for pid, v in prev.items():
        if pid not in new_state and (v[3] if len(v) > 3 else today) >= cutoff:
            new_state[pid] = v
    return changes, new_state


def sp_changes(products, prev, today, brands=None):  # 이전 이름 호환 (테스트용)
    return diff_products(products, prev, today, brands, C.SP_BASE, "Sneaker Politics")


def paged(url: str, max_pages: int = 100, gap: float | None = None) -> list[dict]:
    items = []
    sep = "&" if "?" in url else "?"
    gap = C.REQUEST_GAP if gap is None else gap
    for page in range(1, max_pages + 1):
        data = fetch(f"{url}{sep}limit=250&page={page}", as_json=True)
        prods = data.get("products", [])
        if not prods:   # 빈 페이지가 나와야 끝 (숍에 따라 한 페이지가 250개보다 적게 와도 다음 페이지가 있음)
            break
        items += prods
        time.sleep(gap)
    return items


def brand_collections(shop: dict, cache: dict) -> dict[str, list[str]]:
    """큰 숍: 관심 브랜드별 컬렉션 handle. 7일마다 collections.json에서 다시 찾음."""
    key = shop["name"]
    hit = cache.get(key)
    if hit and hit.get("date", "") >= (now_kst() - timedelta(days=7)).strftime("%Y-%m-%d") \
            and set(hit.get("brands", [])) == set(shop["brands"]):
        return hit["map"]
    cols = []
    for page in range(1, 41):
        data = fetch(f"{shop['base']}/collections.json?limit=250&page={page}", as_json=True)
        if not data.get("collections"):
            break
        cols += data["collections"]
        time.sleep(shop.get("gap") or C.REQUEST_GAP)
    result = {}
    for b in shop["brands"]:
        names = {norm(b)} | {norm(a) for a in C.BRAND_ALIASES.get(norm(b), [])}
        exact = [c for c in cols if norm(c["title"]) in names]
        loose = [c for c in cols if c not in exact and any(norm(c["title"]).startswith(n) for n in names if len(n) >= 4)]
        pick = exact + sorted(loose, key=lambda c: -(c.get("products_count") or 0))
        result[b] = [c["handle"] for c in pick[:C.MAX_COLLECTIONS_PER_BRAND]]
    cache[key] = {"date": now_kst().strftime("%Y-%m-%d"), "brands": list(shop["brands"]), "map": result}
    return result


def shop_products(shop: dict, cache: dict) -> tuple[list[dict], list[str]]:
    """(상품 목록, 컬렉션을 못 찾은 브랜드)"""
    if shop.get("mode") != "collections":
        return paged(f"{shop['base']}/products.json", gap=shop.get("gap")), []
    seen, items, missing = set(), [], []
    for b, handles in brand_collections(shop, cache).items():
        if not handles:
            missing.append(b)
        for h in handles:
            for p in paged(f"{shop['base']}/collections/{h}/products.json", 20, shop.get("gap")):
                if p["id"] not in seen:
                    seen.add(p["id"])
                    items.append(p)
    return items, missing


def newest_vendors(shop: dict) -> dict[str, int]:
    """큰 숍의 새 브랜드 감지용: 최신 상품 몇 페이지의 브랜드."""
    counts: dict[str, int] = {}
    for p in paged(f"{shop['base']}/products.json", C.NEW_BRAND_PAGES, shop.get("gap")):
        v = (p.get("vendor") or "").strip()
        if v:
            counts[v] = counts.get(v, 0) + 1
    return counts


KIND_COLORS = {"세일 신규": "F8CBAD", "할인율 변경": "FCE4D6", "가격 인하": "FCE4D6",
               "재입고": "C6EFCE", "신상품": "DDEBF7"}   # 빨강·주황·주황·초록·파랑 계열 배경
BIG_SALE_PCT = 40   # 이 할인율(%) 이상인 줄은 굵게


def products_excel(changes: list[dict]) -> bytes:
    from openpyxl import Workbook
    from openpyxl.styles import Font, PatternFill
    wb = Workbook()
    ws = wb.active
    ws.title = "이번 변경"
    ws.append(["숍", "구분", "브랜드", "상품명 (누르면 상품 페이지로 이동)", "현재가", "할인율", "정가",
               "남은 사이즈", "이전"])
    for c in ws[1]:
        c.font = Font(bold=True)
    for r in changes:
        ws.append([r["shop"], r["kind"], r["brand"], r["title"], r["price"],
                   r["pct"] / 100 if r["pct"] else None, r["cmp"] or None,
                   ", ".join(str(s) for s in r["sizes"]), r["before"]])
        row = ws.max_row
        big = (r["pct"] or 0) >= BIG_SALE_PCT
        for c in ws[row]:
            c.font = Font(bold=big)
        ws[f"B{row}"].fill = PatternFill("solid", fgColor=KIND_COLORS.get(r["kind"], "FFFFFF"))
        ws[f"E{row}"].number_format = ws[f"G{row}"].number_format = '"$"#,##0.00'
        ws[f"F{row}"].number_format = "0%"
        if r["link"]:   # 상품명을 누르면 바로 이동
            cell = ws[f"D{row}"]
            cell.hyperlink = r["link"]
            cell.font = Font(color="0563C1", underline="single", bold=big)
    for col, w in zip("ABCDEFGHI", (16, 11, 18, 48, 10, 8, 10, 30, 10)):
        ws.column_dimensions[col].width = w
    ws.freeze_panes = "A2"
    ws.auto_filter.ref = ws.dimensions   # 제목 줄 필터 버튼
    buf = io.BytesIO()
    wb.save(buf)
    return buf.getvalue()


sp_excel = products_excel  # 이전 이름 호환

ORDER = {"세일 신규": 0, "할인율 변경": 1, "가격 인하": 2, "재입고": 3, "신상품": 4}


def run_products(tg: Telegram, state: dict, ctx: dict):
    # 예전 Sneaker Politics 기록 파일 이름 변경
    old = STATE / "sp_products.json"
    if old.exists() and not (STATE / "products_sneaker-politics.json").exists() and not DRY:
        old.rename(STATE / "products_sneaker-politics.json")
    if "sp_vendors" in state:
        state.setdefault("vendors", {})["Sneaker Politics"] = state.pop("sp_vendors")
    last = state.setdefault("last_scan", {})
    now = now_kst()
    for shop in C.SHOPS:
        key = f"{shop['name']} 상품 목록"
        if key in state.get("retry", {}):
            due = is_due(state, key, now)
        else:
            prev = last.get(shop["name"])
            due = ctx.get("force") or not prev or (now - datetime.fromisoformat(prev)).total_seconds() >= C.PRODUCT_INTERVAL - 60
        if due:
            last[shop["name"]] = _ts(now)
            shop_unit(shop, tg, state, ctx)


def shop_unit(shop: dict, tg: Telegram, state: dict, ctx: dict):
    """숍 하나: 상품 읽기 → 변경 비교 → 새 브랜드 확인. 실패하면 10분 뒤 이 함수를 다시 실행."""
    today = now_kst().strftime("%Y-%m-%d")
    cache = state.setdefault("collections", {})
    name, fname = shop["name"], f"products_{slug(shop['name'])}.json"
    prev = load(fname, {})
    try:
        products, missing = shop_products(shop, cache)
        last_day = max((v[3] for v in prev.values()), default="")
        last_count = sum(1 for v in prev.values() if v[3] == last_day)
        if not products or len(products) < 0.5 * last_count:
            raise RuntimeError(f"상품 목록이 비정상적으로 적음 ({len(products)}개, 지난번 {last_count}개)")
        track_failure(state, f"{name} 상품 목록", True, "", tg)
    except Exception as e:  # noqa: BLE001
        track_failure(state, f"{name} 상품 목록", False, str(e), tg)
        return
    if missing:
        print(f"[참고] {name}: 브랜드 페이지를 못 찾음 → {', '.join(missing)}")
    brand_sets = state.setdefault("brand_sets", {})
    before = brand_sets.get(name)
    if before is None:   # 이 기능 이전에 쓰던 관심 브랜드
        before = C.BASE_BRANDS + (C.EB_EXTRA if name == "Extra Butter" else [])
    added = [b for b in shop["brands"] if b not in before]
    changes, new_state = diff_products(products, prev, today, shop["brands"], shop["base"], name, added)
    brand_sets[name] = list(shop["brands"])
    print(f"{name}: 상품 {len(products)}개, 알릴 변경 {len(changes) if prev else '(기준 저장)'}")

    # 새 브랜드 입점 감지
    try:
        if shop.get("mode") == "collections":
            counts = newest_vendors(shop)
        else:
            counts = {}
            for p in products:
                v = (p.get("vendor") or "").strip()
                if v:
                    counts[v] = counts.get(v, 0) + 1
        vendors = state.setdefault("vendors", {})
        known = vendors.get(name)
        if known is None:   # 처음엔 숍 조사 결과(state/inventory.json)의 브랜드를 기준으로
            known = list(load("inventory.json", {}).get(name, {}).get("vendors", {})) or None
        if C.NEW_BRAND_ALERT and known is not None:
            known_n = {norm(k) for k in known}
            ctx["new_brands"] += [(name, shop["base"], v, counts[v]) for v in sorted(counts) if norm(v) not in known_n]
        vendors[name] = sorted(set(known or []) | set(counts))
    except Exception as e:  # noqa: BLE001
        print(f"[경고] {name} 새 브랜드 확인 실패: {e}")

    if not prev:
        ctx["started"].append(f"{name} {len(products)}개")
    else:
        ctx["changes"] += changes
    save(fname, new_state)


def report_products(tg: Telegram, ctx: dict):
    if ctx["started"]:
        tg.text("👟 <b>상품 추적 시작</b> — " + ", ".join(ctx["started"]) + "를 기준으로 저장했습니다. "
                "다음 실행부터 관심 브랜드의 변경을 알려드립니다.")
    if ctx["new_brands"]:
        tg.text("🆕 <b>새 브랜드 입점</b>\n" + "\n".join(
            f"  • [{esc(s)}] <a href=\"{b}/collections/vendors?q={requests.utils.quote(v)}\">{esc(v)}</a> (상품 {n}개)"
            for s, b, v, n in ctx["new_brands"]) + "\n관심 브랜드로 추가하려면 Claude에게 말씀하세요.")
    all_changes = ctx["changes"]
    if not all_changes:
        return
    shop_order = {s["name"]: i for i, s in enumerate(C.SHOPS)}
    all_changes.sort(key=lambda r: (shop_order.get(r["shop"], 99), ORDER[r["kind"]], -r["pct"]))
    stamp = now_kst().strftime("%m/%d %H:%M")
    lines = [f"👟 <b>{stamp} 상품 변경 {len(all_changes)}건</b>"]
    for shop in C.SHOPS:
        rows = [r for r in all_changes if r["shop"] == shop["name"]]
        if not rows:
            continue
        cnt = " · ".join(f"{k} {n}" for k in ORDER if (n := sum(1 for r in rows if r["kind"] == k)))
        lines.append(f"\n<b>[{esc(shop['name'])}]</b> {cnt}")
        for r in rows[:C.SHOP_MSG_TOP]:
            price = f"${r['price']:.0f}" + (f" ({r['pct']}%↓)" if r["pct"] else "")
            if r["before"]:
                price += f" ← {r['before']}"
            sizes = ", ".join(str(s) for s in r["sizes"][:8]) + (" …" if len(r["sizes"]) > 8 else "")
            lines.append(f"• [{r['kind']}] <a href=\"{esc(r['link'])}\">{esc(r['brand'])} {esc(r['title'])}</a>\n"
                         f"   {esc(price)} · {esc(sizes)}")
        if len(rows) > C.SHOP_MSG_TOP:
            lines.append(f"  외 {len(rows) - C.SHOP_MSG_TOP}건 — 엑셀 파일 참고")
    tg.text("\n".join(lines))
    tg.document(f"상품변경_{now_kst().strftime('%m%d_%H%M')}.xlsx", products_excel(all_changes),
                caption=f"편집샵 상품 변경 {len(all_changes)}건")


# ================================================================ 메인
def gmail_unit(modes: set, tg: Telegram, state: dict, alerts: list[str]):
    if not is_due(state, "Gmail"):
        return
    try:
        gm = Gmail()
    except Exception as e:  # noqa: BLE001
        if "GMAIL_ADDRESS" in str(e):
            print(e)   # 메일 설정이 없으면 조용히 건너뜀
            return
        track_failure(state, "Gmail", False, str(e), tg)
        return
    try:
        if "events" in modes:
            alerts += run_shop_mail(tg, state, gm)
        if "mail" in modes:
            run_sale_mail(tg, gm)
        track_failure(state, "Gmail", True, "", tg)
    except Exception as e:  # noqa: BLE001
        track_failure(state, "Gmail", False, str(e), tg)
    finally:
        gm.close()


def main(argv: list[str]) -> int:
    modes = set(argv)
    if not modes - {"force"}:   # 비었거나 force만 있으면 전체 실행
        modes |= {"events", "sp", "mail"}
    force = "force" in modes   # 수동 실행 시 상품 확인 주기를 무시하고 바로 확인
    if "products" in modes:
        modes.add("sp")
    tg = Telegram()
    if "test" in modes:
        tg.text("✅ 편집샵 알림봇 연결 테스트입니다. 이 메시지가 보이면 텔레그램 설정 완료!")
        return 0
    state = load("shop_events.json", {})
    alerts: list[str] = []
    ctx = {"changes": [], "started": [], "new_brands": [], "force": force}

    if "events" in modes:
        run_site_events(tg, state, alerts)
    if modes & {"events", "mail"}:
        gmail_unit(modes, tg, state, alerts)
    if "sp" in modes:
        run_products(tg, state, ctx)

    note = state.pop("baseline_note", None)
    if note:
        tg.text("🛍️ <b>편집샵 배너 감시 시작</b> — 현재 할인 관련 문구를 기준으로 저장했습니다. "
                "앞으로 새 문구가 생기면 알려드립니다.\n" + "\n".join(note))
    if alerts:
        alerts.sort(key=lambda a: 0 if "Sneaker Politics" in a else 1)   # Sneaker Politics를 맨 위로
        tg.text(f"🔥 <b>편집샵 할인 이벤트 감지</b> ({now_kst().strftime('%m/%d %H:%M')})\n\n" + "\n\n".join(alerts))
    if "sp" in modes:
        report_products(tg, ctx)
    save("shop_events.json", state)
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
