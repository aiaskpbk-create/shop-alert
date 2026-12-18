"""편집샵 알림 설정 — 사이트가 바뀌거나 조건을 바꿀 때 여기부터 고칩니다."""
import os
import re

# ---------------------------------------------------------------- 1. 사이트 할인 이벤트 (배너 문구)
# 상단 배너·프로모 배너·팝업에서 할인 관련 문구를 읽고, 지난번에 없던 문구가 생기면 알림
EVENT_PAGES = [
    ("Sneaker Politics", "https://sneakerpolitics.com/"),
    ("Extra Butter", "https://extrabutterny.com/"),
    ("CNCPTS", "https://cncpts.com/"),
    ("CNCPTS 세일 페이지", "https://cncpts.com/collections/special-promotions"),
    ("Bodega", "https://bdgastore.com/"),
    ("Notre", "https://www.notre-shop.com/"),
    ("Kith", "https://kith.com/"),
]
# 이 단어가 class/id에 들어간 영역의 글자를 읽음
BANNER_HINTS = ["announcement", "promo", "banner", "marquee", "ticker", "hero", "slideshow", "popup"]
# 이런 영역(상품 카드·메뉴·필터·검색·장바구니·푸터)은 배너가 아니므로 통째로 무시
# class/id를 -, _ 로 나눈 조각 중 하나가 이 단어면 제외
IGNORE_PARTS = {"product", "card", "price", "badge", "swatch", "nav", "navigation", "menu", "facet",
                "facets", "filter", "filters", "search", "cart", "footer", "breadcrumb", "pagination"}
# 할인 문구로 인정할 최소 단어 수 ("Sale", "Gold", "25% off" 같은 조각 제외)
MIN_WORDS = 3
# 할인 관련 문구로 볼 패턴 (대소문자 무시)
DISCOUNT_RE = re.compile(
    r"\b(code|promo|coupon|extra|sitewide|automatic(ally)?|vip|gold|clearance|markdown)\b"
    r"|%\s*off|\d+\s*%|site[- ]wide|at checkout|in[- ]cart|friends\s*(&|and)\s*family"
    r"|black\s*friday|cyber\s*monday|members?\s+(only|exclusive)|\bsale\b",
    re.I,
)

# ---------------------------------------------------------------- 2. Sneaker Politics 상품 추적
SP_BASE = "https://sneakerpolitics.com"
SP_MAX_PAGES = 80          # products.json 250개씩, 최대 페이지
SP_MSG_TOP = 10            # 텔레그램 메시지에 직접 보여줄 상품 수 (나머지는 엑셀)
# 관심 브랜드 — 이 브랜드 상품의 변경만 알림 (사이트의 브랜드(vendor) 이름과 같아야 함, 대소문자 무시)
# 비워 두면 전체 브랜드를 알림. 2026-12-17 기준 사이트 표기와 일치 확인함.
SP_BRANDS = [
    "A Bathing Ape", "Adidas", "Asics", "Carhartt WIP", "Casio", "Fear of God Essentials", "Hoka",
    "Jordan Brand", "Levi Strauss & Co", "Marithe Francois Girbaud", "New Balance", "Nike", "Oakley",
    "On", "Salomon", "Stussy", "Timberland", "Vans",
]
# 사이트에 처음 보는 브랜드가 생기면 알림
SP_NEW_BRAND_ALERT = True

# ---------------------------------------------------------------- 상품 추적 대상 숍 (다중 숍)
# brands: 관심 브랜드 (사이트 표기와 달라도 됨 — 별칭은 BRAND_ALIASES로 맞춤)
BASE_BRANDS = SP_BRANDS
EB_EXTRA = ["Arc'teryx", "AMI Paris", "Comme des Garcons Play", "C.P. Company", "Fear of God", "G-Shock",
            "Levi's", "MM6 Maison Margiela", "Needles", "Sansan Gear", "Stone Island", "thisisneverthat",
            "Thug Club", "UGG"]
# 2026-12-17 후보 브랜드 표에서 고른 20개 (CNCPTS·Bodega·Notre·Kith에 적용)
PICKED_BRANDS = ["Rick Owens", "Satisfy", "Engineered Garments", "A.P.C.", "Our Legacy", "Vivienne Westwood",
                 "Acne Studios", "Bottega Veneta", "Balenciaga", "A. Presse", "Arc'teryx Veilance", "Lemaire",
                 "Loewe", "Miu Miu", "Moncler", "Prada", "Comme des Garcons", "Porter", "Martine Rose", "Margiela"]
SHOPS = [
    {"name": "Sneaker Politics", "base": "https://sneakerpolitics.com", "brands": BASE_BRANDS},
    {"name": "Extra Butter", "base": "https://extrabutterny.com", "brands": BASE_BRANDS + EB_EXTRA, "mode": "collections"},
    {"name": "CNCPTS", "base": "https://cncpts.com", "brands": BASE_BRANDS + PICKED_BRANDS},
    {"name": "Bodega", "base": "https://bdgastore.com", "brands": BASE_BRANDS + PICKED_BRANDS},
    {"name": "Notre", "base": "https://www.notre-shop.com", "brands": BASE_BRANDS + PICKED_BRANDS},
    {"name": "Kith", "base": "https://kith.com", "brands": BASE_BRANDS + PICKED_BRANDS, "mode": "collections",
     "gap": 3.0},   # Kith는 요청이 몰리면 429로 막아서 더 천천히 읽음
]
# mode "collections": 상품이 너무 많은 숍(2만 5천 개 이상)은 전체 대신 관심 브랜드 컬렉션만 읽음

# 사이트마다 브랜드 표기가 달라서 맞춰 주는 별칭 (키는 정규화된 이름: 소문자·영숫자만)
BRAND_ALIASES = {
    "jordanbrand": ["Jordan", "Air Jordan"],
    "abathingape": ["BAPE"],
    "levistraussandco": ["Levi's", "Levis", "Levi`s"],
    "levis": ["Levi Strauss & Co", "Levis", "Levi`s"],
    "on": ["On Running"],
    "fearofgodessentials": ["Essentials", "Fear of God ESSENTIALS", "FOG Essentials"],
    "fearofgod": ["Fear of God Athletics"],
    "stussy": ["Stüssy"],
    "commedesgarconsplay": ["CDG Play", "Play Comme des Garcons", "Comme des Garcons PLAY"],
    "sansangear": ["San San Gear"],
    "gshock": ["G-SHOCK", "G Shock"],
    "amiparis": ["AMI", "Ami Alexandre Mattiussi"],
    "mm6maisonmargiela": ["MM6"],
    "adidas": ["adidas Originals"],
    "nike": ["Nike SB"],
    "cpcompany": ["CP Company"],
    "salomon": ["Salomon Advanced"],
    "margiela": ["Maison Margiela"],
    "commedesgarcons": ["CDG", "Comme des Garcons Homme Plus"],
}
# 협업 표기('Oakley x Metalwood', "Levi's x Sky High Farm")는 앞뒤 브랜드 중 하나가 관심 브랜드면 포함

# 알림에서 뺄 상품 종류 (상품 종류·제목·태그에 이 단어가 있으면 제외)
EXCLUDE_PRODUCT_RE = re.compile(r"sunglass|eyewear|eyeglass|optical|\bglasses\b|\bshades\b|goggle|선글라스|안경", re.I)

REQUEST_GAP = 1.0               # 요청 사이 쉬는 시간(초) — 너무 빠르면 사이트가 막음(429)
MAX_COLLECTIONS_PER_BRAND = 3   # 큰 숍에서 브랜드당 읽을 컬렉션 수
NEW_BRAND_PAGES = 3             # 큰 숍의 새 브랜드 감지: 최신 상품 몇 페이지를 볼지
NEW_BRAND_ALERT = True          # 새 브랜드 입점 알림
PRODUCT_INTERVAL = 900          # 상품(신상품·세일·재입고·가격 인하) 확인 간격(초) = 15분. 배너·메일은 매 실행(5분)
RETRY_WAIT = 600               # 실패 시 다시 시도하기까지 기다리는 시간(초) = 10분
RETRY_ROUNDS = 3               # 첫 시도 포함 몇 번 시도할지. 다 실패하면 바로 텔레그램 경고
SHOP_MSG_TOP = 6                # 메시지에 숍별로 직접 보여줄 상품 수 (나머지는 엑셀)

# ---------------------------------------------------------------- 3. 메일 (Gmail IMAP)
# 편집샵 할인 메일 감지: 최근 1일, 이 발신처
SHOP_MAIL_QUERY = "newer_than:1d from:(sneakerpolitics OR extrabutter OR extrabutterny OR cncpts OR bdgastore OR notre-shop OR kith)"
SHOP_MAIL_EVENT_RE = re.compile(
    r"\b(code|promo|extra|automatic(ally)?|vip|gold|members?|exclusive|sitewide)\b|%\s*off|\d+\s*%"
    r"|at checkout|in[- ]cart|friends\s*(&|and)\s*family|black\s*friday|cyber\s*monday",
    re.I,
)
# Sneaker Politics 골드티어 계정 (이 주소로 온 메일은 '골드티어 계정 수신' 표시)
GOLD_ACCOUNT = os.environ.get("GOLD_ACCOUNT", "").strip()   # 골드 회원 이메일 — 공개 저장소라 GitHub Secrets에 보관

# 세일 메일 정리: 최근 2일, 아직 '세일' 라벨이 없는 메일
SALE_LABEL = "세일"
SALE_MAIL_QUERY = (
    'newer_than:2d -label:세일 (sale OR "% off" OR "off select" OR discount OR "promo code" OR coupon '
    'OR "friends & family" OR "black friday" OR "cyber monday" OR clearance OR markdown OR "final hours" '
    'OR "last chance" OR 세일 OR 할인 OR 쿠폰 OR 특가 OR 타임딜)'
)
# 제목에 이런 표현이 있어야 세일 메일로 봄
SALE_INCLUDE_RE = re.compile(
    r"sale|%\s*off|\boff\b|discount|promo|\bcode\b|coupon|friends\s*(&|and)\s*family|black\s*friday"
    r"|cyber\s*monday|clearance|markdown|final hours|last chance|세일|할인|쿠폰|특가|타임딜|최대\s*\d+\s*%",
    re.I,
)
# 제목에 이런 표현이 있으면 세일 메일이 아님 (주문·배송·보안·신상품·항공권 등)
SALE_EXCLUDE_RE = re.compile(
    r"\border\b|주문|결제|배송|shipped|shipping confirmation|delivered|receipt|영수증|invoice|password|비밀번호"
    r"|security|보안|verify|verification|인증|sign[- ]?in|로그인|\bcart\b|장바구니|new arrivals?|신상품|출시"
    r"|release|launch|항공|flight|airfare",
    re.I,
)
