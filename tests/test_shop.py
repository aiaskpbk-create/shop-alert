"""편집샵 봇 파서 테스트 — 배너 HTML은 2026-12-17 실제 사이트에서 받은 조각."""
import email
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import shop_bot as S  # noqa: E402

SP_BANNER = """<section class="announcement-bar w-full relative"><div class="announcement-bar__marquee"><div class="announcement-bar__track">
<div class="announcement-bar__set" js-announcement-set> <div class="announcement-bar__item" > <div class="announcement-bar__text rte"><p>JOIN THE POLITICS VIP CLUB NOW AND ACCESS EXCLUSIVE BENEFITS</p></div> </div> </div>
<div class="announcement-bar__set" js-announcement-set> <div class="announcement-bar__item" > <div class="announcement-bar__text rte"><p>JOIN THE POLITICS VIP CLUB NOW AND ACCESS EXCLUSIVE BENEFITS</p></div> </div> </div>
</div></div></section><main><h2>New Arrivals</h2><p>Nike Dunk Low 20% cheaper elsewhere</p></main>"""

EB_BANNER = """<div class="announcement-bar js-announcement-bar"> <div class="announcement-bar__inner"> <div class="announcement-bar__messages" aria-live="polite">
<div class="announcement-bar__container" role="region" aria-label="Announcement" > <a href="/pages/holiday-hours" rel="announcement-bar-link" class="announcement-bar__content" >
<span class="announcement-bar__message"> SHIPPING DELAYS DUE TO HIGH VOLUME </span><span class="announcement-bar__link"> VIEW INFO </span> </a> </div></div></div></div>"""

CN_BANNER = """<div class="promo-banner" id="PromoBanner-promo-banner" role="region" aria-label="Promotions"> <div class="promo-banner__slide active">
<a href="/collections/recently-added" class="promo-banner__slide-link" aria-label="Order by 12/18 for delivery by Christmas with ground shipping">
<div class="promo-banner__media"><img src="x.jpg" alt=""></div></a></div></div>"""

CN_EVENT = CN_BANNER.replace("Order by 12/18 for delivery by Christmas with ground shipping",
                             "EXTRA 20% OFF SALE WITH CODE HOLIDAY20")


NOISE = """<s-header class="site-header"><nav class="header__nav"><ul class="header__nav-list"><li class="header__nav-item"><a class="header__nav-link">SALE</a></li></ul></nav></s-header>
<main id="MainContent" class="main drawer-background modal-background">
<div class="swiper-slide"><product-card class="product-card relative"><a class="product-card__badge product-card__badge--sale">25% off</a>
<a class="product-card__image"><img alt="adidas Samba OG - Solar Gold/Core Black on sale now"></a></product-card></div>
<div class="hero-banner"><h2>HOLIDAY SALE: EXTRA 15% OFF AT CHECKOUT</h2></div></main>
<div class="modal__content"><div class="modal__body"><ul class="nav__list"><li class="nav__item"><a class="nav__link"><span>Extra Butter</span></a></li></ul></div></div>
<aside id="main-collection-filters" class="facets-wrapper filter-modal-content"><div class="filter-modal"><label class="facet-checkbox"><span>Gold</span></label></div></aside>
<div class="collection-hero"><h1 class="collection-hero__title">Sale</h1></div>"""


def test_banner_noise_removed():
    # 2026-12-17 첫 실행에서 잡혔던 메뉴·상품 카드·필터 문구는 빠지고, 진짜 배너만 남아야 함
    assert S.banner_texts(NOISE) == ["HOLIDAY SALE: EXTRA 15% OFF AT CHECKOUT"]


def test_banner_texts():
    assert S.banner_texts(SP_BANNER) == ["JOIN THE POLITICS VIP CLUB NOW AND ACCESS EXCLUSIVE BENEFITS"]
    assert S.banner_texts(EB_BANNER) == []          # 할인 문구 아님
    assert S.banner_texts(CN_BANNER) == []
    assert S.banner_texts(CN_EVENT) == ["EXTRA 20% OFF SALE WITH CODE HOLIDAY20"]


def prod(pid, price, cmp=None, avail=(True,), sizes=("9",)):
    return {"id": pid, "title": f"Shoe {pid}", "vendor": "Nike", "handle": f"shoe-{pid}",
            "variants": [{"price": str(price), "compare_at_price": (str(cmp) if cmp else None),
                          "available": a, "option1": s} for a, s in zip(avail, sizes)]}


def test_sp_changes():
    prev = {"1": [100.0, None, 0, "2026-12-16"],        # → 세일 신규
            "2": [80.0, 100.0, 20, "2026-12-16"],       # → 할인율 변경 (20→40)
            "3": [100.0, None, 0, "2026-12-16"],        # 변화 없음
            "4": [100.0, None, 0, "2026-12-16"]}        # 품절로 바뀜 → 알림 없음
    products = [prod(1, 70, 100), prod(2, 60, 100), prod(3, 100), prod(4, 100, avail=(False,)),
                prod(5, 150), prod(6, 150, avail=(False,))]   # 5 신상품, 6 신상품이지만 품절
    changes, state = S.sp_changes(products, prev, "2026-12-17")
    kinds = {c["title"]: c["kind"] for c in changes}
    assert kinds == {"Shoe 1": "세일 신규", "Shoe 2": "할인율 변경", "Shoe 5": "신상품"}
    c1 = next(c for c in changes if c["title"] == "Shoe 1")
    assert c1["pct"] == 30 and c1["before"] == "$100.00"
    assert state["4"][3] == "2026-12-17" and "6" in state
    assert S.sp_excel(changes)[:2] == b"PK"           # xlsx(zip) 생성


def test_sp_brand_filter():
    a, b = prod(1, 100), prod(2, 100)
    b["vendor"] = "Some Other Brand"
    changes, state = S.sp_changes([a, b], {"9": [1.0, None, 0, "2026-12-16"]}, "2026-12-17", ["nike"])
    assert [c["title"] for c in changes] == ["Shoe 1"]       # 관심 브랜드만 알림
    assert "2" in state                                       # 다른 브랜드도 기록은 함


def test_brand_aliases():
    keys = S.brand_keys(["Jordan Brand", "Arc'teryx", "Stussy", "Fear of God Essentials", "On"])
    for vendor in ["Air Jordan", "Arc`teryx", "Stüssy", "Fear of God ESSENTIALS", "Essentials", "On Running", "On"]:
        assert S.norm(vendor) in keys, vendor
    assert S.norm("Onitsuka Tiger") not in keys


def test_brand_collections_pick(monkeypatch):
    cols = [{"handle": "air-jordan", "title": "Air Jordan", "products_count": 115},
            {"handle": "air-jordan-apparel", "title": "Air Jordan Apparel", "products_count": 155},
            {"handle": "jordan-brand-x-aleali", "title": "Jordan Brand x Aleali May", "products_count": 14},
            {"handle": "nike", "title": "Nike", "products_count": 65},
            {"handle": "onitsuka", "title": "Onitsuka Tiger", "products_count": 30}]
    monkeypatch.setattr(S, "fetch", lambda url, as_json=False: {"collections": cols if "page=1" in url else []})
    monkeypatch.setattr(S.C, "REQUEST_GAP", 0)
    m = S.brand_collections({"name": "X", "base": "https://x", "brands": ["Jordan Brand", "Nike", "On"]}, {})
    assert m["Jordan Brand"][0] == "air-jordan" and "air-jordan-apparel" in m["Jordan Brand"]
    assert m["Nike"] == ["nike"] and m["On"] == []        # 'On'은 짧아서 'Onitsuka'로 잘못 잡지 않음


def test_sp_cheapest_available_size():
    p = prod(9, 0, avail=(False, True, True), sizes=("8", "9", "10"))
    p["variants"][0]["price"] = "50"
    p["variants"][1].update(price="90", compare_at_price="120")
    p["variants"][2].update(price="110", compare_at_price="120")
    s = S.sp_summarize(p)
    assert s["price"] == 90 and s["cmp"] == 120 and s["pct"] == 25 and s["sizes"] == ["9", "10"]


def test_imap_utf7():
    assert S.imap_utf7("세일") == "&wTjHfA-"   # imapclient 라이브러리 결과와 동일
    assert S.imap_utf7("A&B") == "A&-B"


def test_mail_summary(monkeypatch):
    monkeypatch.setattr(S.C, "GOLD_ACCOUNT", "gold-member@example.com")
    raw = ("From: Sneaker Politics <hello@sneakerpolitics.com>\r\nTo: gold-member@example.com\r\n"
           "Subject: =?utf-8?q?Gold_members=3A_extra_25=25_off_ends_tonight?=\r\n"
           "Date: Wed, 16 Dec 2026 10:00:00 -0600\r\nContent-Type: text/html; charset=utf-8\r\n\r\n"
           "<p>Use code <b>GOLD25</b> at checkout.</p>")
    info = S.mail_summary(email.message_from_string(raw))
    assert info["subject"] == "Gold members: extra 25% off ends tonight"
    assert info["code"] == "GOLD25" and info["pct"] == "25%" and info["gold"]
    assert info["when"] == "12/17 01:00"
    assert S.find_code("Free shipping code applies") == ""   # 일반 단어는 코드로 보지 않음


def test_sale_filters():
    import shop_config as C
    ok = ["Final hours: 30% off everything", "겨울 세일 최대 70%", "Friends & Family is here"]
    no = ["Your order has shipped", "주문이 완료되었습니다 (할인 적용)", "New arrivals: Nike", "Items left in your cart - 10% off"]
    assert all(C.SALE_INCLUDE_RE.search(s) and not C.SALE_EXCLUDE_RE.search(s) for s in ok)
    assert all(not (C.SALE_INCLUDE_RE.search(s) and not C.SALE_EXCLUDE_RE.search(s)) for s in no)


def test_split_message():
    parts = S.split_message("\n".join(["x" * 100] * 100), limit=1000)
    assert all(len(p) <= 1000 for p in parts) and sum(p.count("x") for p in parts) == 10000


def test_brand_match_collabs_and_variants():
    keys = S.brand_keys(["Oakley", "Levi Strauss & Co", "Salomon", "Fear of God Essentials", "Adidas"])
    for v in ["Oakley x Metalwood", "Levi's x Sky High Farm Goods", "SALOMON ADVANCED", "FOG Essentials", "adidas x Entire Studios"]:
        assert S.brand_match(v, keys), v
    assert not S.brand_match("KHAITE x Oliver Peoples", keys)
    assert not S.brand_match("Human Essentials x Nobody", S.brand_keys(["Nike"]))


def test_restock_price_drop_and_sunglasses():
    prev = {"1": [None, None, 0, "2026-12-16", 100.0],      # 품절이었음 → 재입고
            "2": [120.0, None, 0, "2026-12-16", 120.0],     # 정가 120 → 100 가격 인하
            "3": [100.0, None, 0, "2026-12-16", 100.0],     # 싼 사이즈만 품절 → 인하 아님
            "4": [100.0, None, 0, "2026-12-16", 100.0]}     # 선글라스 → 제외
    p3 = prod(3, 100, avail=(False, True), sizes=("8", "9"))
    p3["variants"][1]["price"] = "130"                       # 남은 사이즈가 더 비쌈
    p4 = prod(4, 80)
    p4["product_type"] = "Sunglasses"
    changes, state = S.sp_changes([prod(1, 100), prod(2, 100), p3, p4], prev, "2026-12-17", ["nike"])
    kinds = {c["title"]: (c["kind"], c["before"]) for c in changes}
    assert kinds == {"Shoe 1": ("재입고", "품절"), "Shoe 2": ("가격 인하", "$120.00")}
    assert state["2"][4] == 100.0


def test_retry_then_alert():
    from datetime import timedelta
    sent = []
    tg = type("T", (), {"text": lambda self, m: sent.append(m)})()
    state, t0 = {}, S.now_kst()
    S.track_failure(state, "X 숍", False, "boom", tg, now=t0)                    # 1번째 실패
    assert not S.is_due(state, "X 숍", t0 + timedelta(minutes=5))              # 5분 뒤엔 건너뜀
    assert S.is_due(state, "X 숍", t0 + timedelta(minutes=10))
    S.track_failure(state, "X 숍", True, "", tg, now=t0 + timedelta(minutes=10))  # 2번째에 성공
    assert not sent and "X 숍" not in state["retry"]
    for k in range(3):                                                           # 3번 연속 실패 → 경고 1번
        S.track_failure(state, "Y 숍", False, "down", tg, now=t0 + timedelta(minutes=10 * k))
    assert len(sent) == 1 and "3번 시도" in sent[0]
    for k in range(3):                                                           # 계속 실패해도 경고 반복 안 함
        S.track_failure(state, "Y 숍", False, "down", tg, now=t0 + timedelta(minutes=40 + 10 * k))
    assert len(sent) == 1
    S.track_failure(state, "Y 숍", True, "", tg)                                 # 복구 알림
    assert len(sent) == 2 and "정상" in sent[1]


def test_gold_needs_secret(monkeypatch):
    import email as em
    monkeypatch.setattr(S.C, "GOLD_ACCOUNT", "")
    msg = em.message_from_string("From: a@kith.com\nTo: x@example.com\nSubject: Sale 20% off\n\nhi")
    assert S.mail_summary(msg)["gold"] is False


def test_newly_added_brand_is_quiet():
    a = prod(1, 100)
    a["vendor"] = "Rick Owens"
    changes, state = S.diff_products([a, prod(2, 100)], {"9": [1.0, None, 0, "2026-12-16"]}, "2026-12-17",
                                     ["Nike", "Rick Owens"], "https://x", "Kith", ["Rick Owens"])
    assert [c["title"] for c in changes] == ["Shoe 2"] and "1" in state


def test_excel_layout():
    import io
    from openpyxl import load_workbook
    rows = [{"shop": "Kith", "kind": "세일 신규", "brand": "Nike", "title": "Shoe", "before": "", "price": 60.0,
             "cmp": 100.0, "pct": 40, "sizes": [9, 10], "link": "https://kith.com/products/shoe"},
            {"shop": "Notre", "kind": "신상품", "brand": "Asics", "title": "Run", "before": "", "price": 150.0,
             "cmp": None, "pct": 0, "sizes": [8], "link": "https://notre-shop.com/products/run"}]
    ws = load_workbook(io.BytesIO(S.products_excel(rows))).active
    assert [c.value for c in ws[1]][:6] == ["숍", "구분", "브랜드", "상품명 (누르면 상품 페이지로 이동)", "현재가", "할인율"]
    assert ws["D2"].hyperlink.target == rows[0]["link"] and ws.max_column == 9
    assert ws["F2"].value == 0.4 and ws["F2"].number_format == "0%" and ws["E2"].number_format == '"$"#,##0.00'
    assert ws["A2"].font.b and ws["D2"].font.b and not ws["A3"].font.b   # 40% 이상만 굵게
    assert ws["B2"].fill.fgColor.rgb.endswith("F8CBAD") and ws.auto_filter.ref == "A1:I3"
