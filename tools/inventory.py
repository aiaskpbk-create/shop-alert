"""숍별 브랜드·컬렉션 조사 (한 번씩 수동 실행) → state/inventory.json

- 재고 있는 상품 기준 브랜드(vendor)별 상품 수
- 컬렉션(handle, title) 목록 — 큰 숍은 브랜드 컬렉션만 읽어 추적하기 위해 사용
Shopify 공개 products.json은 100페이지(25,000개)까지만 읽힘.
"""
import json
import sys
import time
from pathlib import Path

import requests

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import shop_config as C  # noqa: E402

UA = "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/131.0 Safari/537.36"
s = requests.Session()
s.headers["User-Agent"] = UA


def get(url):
    for i in range(3):
        try:
            r = s.get(url, timeout=40)
            if r.status_code == 400:
                return None
            r.raise_for_status()
            return r.json()
        except Exception as e:  # noqa: BLE001
            print("retry", url, e)
            time.sleep(5 * (i + 1))
    return None


out = {}
for shop in C.SHOPS:
    base = shop["base"]
    vendors, total, avail, pages = {}, 0, 0, 0
    for p in range(1, 101):
        j = get(f"{base}/products.json?limit=250&page={p}")
        if not j or not j.get("products"):
            break
        pages = p
        for x in j["products"]:
            total += 1
            if any(v.get("available") for v in x.get("variants", [])):
                avail += 1
                vendors[x["vendor"]] = vendors.get(x["vendor"], 0) + 1
        time.sleep(0.3)
    cols = []
    for p in range(1, 41):
        j = get(f"{base}/collections.json?limit=250&page={p}")
        if not j or not j.get("collections"):
            break
        cols += [{"handle": c["handle"], "title": c["title"], "count": c.get("products_count")} for c in j["collections"]]
        time.sleep(0.3)
    out[shop["name"]] = {"pages": pages, "total": total, "available": avail, "capped": pages == 100,
                         "vendors": vendors, "collections": cols}
    print(f"{shop['name']}: 상품 {total} (재고 {avail}), 페이지 {pages}, 브랜드 {len(vendors)}, 컬렉션 {len(cols)}")

Path("state").mkdir(exist_ok=True)
Path("state/inventory.json").write_text(json.dumps(out, ensure_ascii=False, indent=1), encoding="utf-8")
