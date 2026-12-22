"""한 번의 GitHub Actions 실행 안에서 shop_bot.py를 5분마다 반복 실행.

GitHub 예약 실행은 5분으로 설정해도 실제로는 수십 분씩 늦게 돌기 때문에,
실행 하나가 LOOP_MINUTES(기본 340분, 약 5시간 40분) 동안 켜져 있으면서 직접 반복한다.
(GitHub 작업 1개의 최대 실행 시간은 6시간)
끝나면 대기 중이던 다음 예약 실행이 바로 이어받는다.
배너·메일은 매 회차, 상품은 15분마다(shop_config.PRODUCT_INTERVAL) — shop_bot.py가 판단.
회차마다 state/ 변경을 커밋해서, 중간에 끊겨도 기록이 남는다.
"""
from __future__ import annotations

import os
import shutil
import subprocess
import sys
import tempfile
import time
from pathlib import Path

INTERVAL = int(os.environ.get("LOOP_INTERVAL", "300"))   # 5분
LOOP_MINUTES = int(os.environ.get("LOOP_MINUTES", "0"))   # 0이면 한 번만 실행


def sh(*cmd: str) -> int:
    return subprocess.call(list(cmd))


def save_state(tries: int = 3):
    """state/를 저장소에 올림. 이 실행의 기록이 가장 최신이므로 충돌 시 이 실행의 state/를 그대로 씀.
    (앞 실행의 마지막 저장과 겹쳐도 막히지 않게: 최신 저장소를 받은 뒤 state/만 덮어쓰고 커밋)
    최신 코드도 함께 받아와서, 반복 중에 고친 코드가 다음 회차부터 적용됨."""
    for _ in range(tries):
        tmp = Path(tempfile.mkdtemp())
        shutil.copytree("state", tmp / "state")
        sh("git", "fetch", "-q", "origin", "main")
        sh("git", "reset", "-q", "--hard", "origin/main")
        shutil.rmtree("state")
        shutil.copytree(tmp / "state", "state")
        shutil.rmtree(tmp)
        sh("git", "add", "state/")
        if sh("git", "diff", "--cached", "--quiet") == 0:
            return
        sh("git", "commit", "-q", "-m", "편집샵 확인 기록 업데이트")
        if sh("git", "push", "-q", "origin", "HEAD:main") == 0:
            return
        print("[경고] 기록 저장이 겹쳐서 다시 시도", flush=True)
        time.sleep(5)


def sync_latest():
    """시작 전에 앞 실행이 마지막으로 저장한 기록·코드를 그대로 받아옴.
    (예약 실행은 '예약된 시점'의 커밋으로 체크아웃되어, 대기하는 동안 앞 실행이 저장한 기록이 빠져 있을 수 있음)"""
    sh("git", "fetch", "-q", "origin", "main")
    sh("git", "reset", "-q", "--hard", "origin/main")


def main() -> int:
    args = sys.argv[1:]
    end = time.time() + LOOP_MINUTES * 60
    n = 0
    if LOOP_MINUTES > 0:
        sync_latest()
    while True:
        n += 1
        start = time.time()
        print(f"\n===== {n}회차 =====", flush=True)
        code = subprocess.call([sys.executable, "shop_bot.py", *args])
        if code != 0:
            print(f"[경고] {n}회차가 오류로 끝남 (종료 코드 {code}) — 다음 회차에 계속", flush=True)
        save_state()
        nxt = start + INTERVAL
        if LOOP_MINUTES <= 0 or nxt >= end:
            return 0
        time.sleep(max(0, nxt - time.time()))


if __name__ == "__main__":
    sys.exit(main())
