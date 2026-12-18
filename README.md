# 편집샵 할인 텔레그램 알림봇

Sneaker Politics · Extra Butter · CNCPTS · Bodega · Notre · Kith의 할인·상품 소식을 텔레그램(`@bunanshop_alert_bot`)으로 보냅니다.
GitHub Actions 실행 하나가 약 5시간 40분 동안 켜져 있으면서 5분마다 확인하고(`loop.py`), 끝나면 다음 예약 실행이 이어받습니다. 실행할 때 AI 토큰을 쓰지 않습니다.

## 하는 일

| 기능 | 이름 | 주기 | 내용 |
|---|---|---|---|
| 배너 할인 문구 감지 | `events` | 5분 | 각 사이트 메인(및 CNCPTS 세일 페이지) 배너·프로모 영역의 할인 문구 중 **처음 보는 문구**를 알림 |
| 편집샵 할인 메일 감지 | `events` | 5분 | Gmail에서 최근 1일 편집샵 발신 메일 중 코드·추가할인·회원 할인 메일 알림. 골드 회원 계정으로 온 메일은 표시 |
| 상품 추적 | `sp` | 15분 | 관심 브랜드 상품의 신상품·세일 신규·할인율 변경·가격 인하·재입고를 요약 메시지 + 엑셀로 보냄. 새 브랜드 입점도 알림. 선글라스·안경류 제외 |
| 세일 메일 정리 | `mail` | 5분 | 최근 2일 세일·할인 메일에 Gmail `세일` 라벨을 붙이고 요약. 보관·삭제·읽음 처리는 하지 않음 |

설정(숍·관심 브랜드·키워드·주기 등)은 `shop_config.py`에 있습니다.

## 필요한 Secrets (Settings → Secrets and variables → Actions)

이 저장소는 공개 저장소라 개인 정보는 모두 Secrets에만 둡니다.

- `TELEGRAM_BOT_TOKEN`: 편집샵 봇 토큰
- `TELEGRAM_CHAT_ID`: 알림 받을 텔레그램 채팅 번호
- `GMAIL_ADDRESS`, `GMAIL_APP_PASSWORD`: Gmail 주소와 Google 앱 비밀번호. 없으면 메일 기능만 건너뜀
- `GOLD_ACCOUNT`: 골드 회원 이메일 주소. 없으면 골드 표시만 빠짐

## 수동 실행

Actions → 편집샵 할인 알림 → Run workflow. `modes` 칸에 `test`(연결 확인), `events`, `sp`, `mail`, `force`(상품 주기 무시하고 바로 확인) 중 원하는 것을 띄어쓰기로 적고, 비우면 평소처럼 실행.

## 기록과 경고

- `state/` 폴더에 확인한 배너 문구, 상품 상태가 저장됩니다(자동 커밋).
- 읽기에 실패하면 10분 뒤 다시 시도하고, 첫 시도 포함 3번 모두 실패하면 텔레그램으로 바로 경고합니다. 정상으로 돌아오면 다시 알려줍니다. 사이트 구조가 바뀐 경우이니 Claude에게 수정을 요청하세요.

## 한계

- 배너가 그림(이미지)으로만 되어 있으면 글자를 읽지 못합니다.
- 메일은 제목·코드·할인율만 뽑습니다. 조건·마감일은 메일 본문에서 확인하세요.

## 테스트

```
pip install -r requirements.txt pytest
python -m pytest -q            # 실제 사이트 HTML 조각으로 파서 확인
DRY_RUN=1 python shop_bot.py   # 텔레그램 없이 결과만 출력
```
