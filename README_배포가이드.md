# 🚇 실시간 지하철 — 외부 배포 패키지(배포 가이드)

서울 열린데이터광장 **OA-12601(서울시 지하철 실시간 열차 위치정보 · realtimePosition)** 로 1~9호선 실시간 열차 위치·도착 정보와 노선도를 보여 주는 **독립 PWA 웹앱**입니다. Render · Railway · Cloudtype · Docker 등 어떤 호스팅에도 그대로 올릴 수 있도록 Flask 서버 + 정적 PWA 파일로 묶은 패키지입니다.

> 운영 중인 사내 미니앱과는 별개 폴더이며, 원본은 수정하지 않았습니다.
> 인증키는 **환경변수 `SEOUL_API_KEY`로만** 주입합니다. 코드·이미지·깃 저장소에 키를 넣지 마세요.

---

## 1. 패키지 구성

```
subway-live-prod/
├── app.py                  # Flask 서버 (OA-12601 조회, 15초 캐시, 노선도 생성, PWA 라우트)
├── static/
│   ├── index.html          # 앱 화면 (단일 파일, PWA 메타태그·서비스워커 등록 포함)
│   ├── manifest.json       # PWA 매니페스트 (앱 이름: 실시간 지하철, standalone)
│   ├── sw.js               # 서비스워커 (앱 셸 캐싱, /api/는 항상 네트워크 우선)
│   └── icon.svg            # 앱 아이콘
├── requirements.txt        # flask>=3.0, gunicorn>=22.0
├── Dockerfile              # python:3.11-slim, non-root, gunicorn 2 workers
├── Procfile                # web: gunicorn -w 2 -b 0.0.0.0:$PORT app:app
├── .env.example            # 환경변수 예시 (SEOUL_API_KEY, PORT)
├── .gitignore              # .env, __pycache__, *.pyc, .DS_Store
└── README_배포가이드.md     # 이 파일
```

### 서버 라우트

| 메서드 | 경로 | 설명 |
|---|---|---|
| GET | `/` | 앱 화면(`static/index.html`) |
| GET | `/manifest.json` | PWA 매니페스트 |
| GET | `/sw.js` | 서비스워커 (캐시 금지 헤더로 최신 유지) |
| GET | `/icon.svg` | 앱 아이콘 (`/favicon.ico`도 같은 아이콘 반환) |
| GET | `/health` | 헬스 체크 → `{"ok": true}` 200 |
| GET | `/api/load` | 기본 역·프리셋·지원 노선 목록. 키가 없으면 200과 함께 `oa12601_enabled:false`, `setup_required:true`, `notice`(한국어 안내) 반환 |
| GET | `/api/arrivals?station=안양역&force=0` | 실시간 열차 조회. 키가 없으면 크래시 없이 200과 `ok:false`, `error`(한국어 안내) 반환 |
| GET | `/api/metro-map` | `static/seoul-metro-map.svg`가 있으면 반환(없으면 404). 화면의 전체 노선도는 `index.html`에 인라인 SVG로 들어 있어 이 파일 없이도 동작 |

### 환경변수

| 변수 | 필수 | 기본값 | 설명 |
|---|---|---|---|
| `SEOUL_API_KEY` | ✅ | (없음) | 서울 열린데이터광장 OA-12601 인증키. **이 변수에서만 읽습니다.** |
| `PORT` | | `8000` | 서버 포트. 대부분의 호스팅이 자동으로 주입합니다. |
| `DATA_DIR` | | 시스템 임시 폴더(`/tmp/subway-live-prod`) | 15초 캐시 SQLite(`cache.sqlite`) 저장 위치 |
| `DEFAULT_STATION` | | `안양역` | 첫 방문 시 기본 역 |

- 사내 미니앱에 있던 키 파일 읽기·사내 상태 파일·내부 전용 환경변수 의존은 외부 배포용에서 제거했고, 키는 `SEOUL_API_KEY` 하나만 씁니다.
- 원본의 `maps arrivals` 보조 조회(`subprocess`)는 로컬 개발 환경에 `maps` 명령이 있을 때만 동작하도록 `shutil.which("maps")`로 감지합니다. 외부 호스팅에는 이 명령이 없으므로, 키가 없거나 조회에 실패하면 항상 한국어 안내 JSON을 반환합니다.

---

## 2. 서울 열린데이터광장 OA-12601 인증키 발급

1. <https://data.seoul.go.kr> 에 로그인(회원가입)합니다.
2. 데이터셋 **OA-12601 서울시 지하철 실시간 열차 위치정보(realtimePosition)** 페이지로 이동합니다.
   - <https://data.seoul.go.kr/dataList/OA-12601/A/1/datasetView.do>
   - Open API 명세에서 서비스명이 `realtimePosition`인지 확인합니다(주소 형식: `http://swopenapi.seoul.go.kr/api/subway/{인증키}/json/realtimePosition/0/200/{호선명}`).
3. **활용신청**을 눌러 신청합니다(개발/운영 단계 자동승인인 경우가 많지만 심사가 있으면 승인 후 사용).
4. 발급된 **일반 인증키**를 복사합니다. (URL 경로에 들어가는 키이므로 코드에서 URL 인코딩을 처리하지만, **Encoding 키**를 쓰는 편이 안전합니다.)
5. 이 키를 **호스팅 대시보드의 환경변수 `SEOUL_API_KEY`** 에만 저장합니다. `.env` 파일·문서·깃 커밋·스크린샷에 남기지 마세요.

> 참고: 서울 열린데이터광장의 실시간 지하철 OpenAPI 안내에는 **하루 최대 1,000건** 요청 한도가 안내되어 있습니다(호출 1회 최대 1,000건). 한도를 넘기면 `ERROR-337`(이용 한도 초과)이 돌아옵니다. 자세한 내용은 아래 **출시 전 체크리스트 ①** 을 꼭 확인하세요.
>
> 서버 통신은 서울시 엔드포인트가 현재 **HTTP만 응답**하므로 원본과 같은 `http://swopenapi.seoul.go.kr` 주소를 사용합니다.

---

## 3. 로컬에서 먼저 테스트하기

### 3-1. 개발 서버 실행

```bash
cd subway-live-prod
python3 -m venv .venv && source .venv/bin/activate
pip install -r requirements.txt

# 키 없이 먼저 실행해 보기 (안내 메시지가 깔끔하게 나오는지 확인)
python3 app.py
# → http://localhost:8000

# 키를 넣고 실행
export SEOUL_API_KEY="발급받은_인증키"
export PORT=8000
python3 app.py
```

`.env` 파일을 쓰고 싶다면 `.env.example`을 `.env`로 복사해 값을 채운 뒤, 셸에서 직접 읽어 넣으세요(서버는 `.env`를 자동으로 읽지 않습니다 — 호스팅 환경변수를 쓰는 것과 같은 방식입니다).

```bash
cp .env.example .env     # .env 에 SEOUL_API_KEY 입력 (.env 는 커밋 금지)
set -a; source .env; set +a
python3 app.py
```

### 3-2. gunicorn(운영 방식)으로 실행

```bash
gunicorn -w 2 -b 0.0.0.0:${PORT:-8000} app:app
```

### 3-3. Docker로 실행

```bash
docker build -t subway-live-prod .
docker run --rm -p 8000:8000 -e SEOUL_API_KEY="발급받은_인증키" subway-live-prod
```

### 3-4. 동작 확인

```bash
curl -i http://localhost:8000/health
# HTTP/1.1 200 OK / {"ok":true}

curl -s http://localhost:8000/api/load | python3 -m json.tool
# oa12601_enabled: true (키 설정 시)

curl -s "http://localhost:8000/api/arrivals?station=금정역" | python3 -m json.tool
# ok: true, by_line["1호선"], by_line["4호선"], maps_branch ...

# 키 없이도 200 + 한국어 안내가 떠야 함 (code: SEOUL_API_KEY_MISSING)
curl -i "http://localhost:8000/api/arrivals?station=금정역"
```

브라우저에서 `http://localhost:8000` 을 열면 화면이 뜨고, Chrome/Edge 개발자 도구 → **Application → Manifest / Service Workers** 에서 PWA 설치 가능 여부를 확인할 수 있습니다. (`localhost`는 HTTPS 없이도 서비스워커가 동작합니다.)

---

## 4. 호스팅별 배포 순서

공통 준비물: 이 폴더(`subway-live-prod/`)를 새 Git 저장소(비공개 권장)에 푸시하거나, 저장소에 넣기 싫으면 플랫폼의 CLI·Docker 배포를 사용합니다. **`.env`는 절대 커밋하지 않습니다**(`.gitignore`에 포함).

### 4-1. Render

1. <https://dashboard.render.com> 로그인 → **New + → Web Service**.
2. Git 저장소를 연결하고, Root Directory를 `subway-live-prod`(저장소 루트가 이 폴더면 비움)로 지정.
3. 설정
   - Runtime: **Docker** (저장소에 `Dockerfile`이 있으면 자동 감지) — 또는 Python으로 두려면 Build `pip install -r requirements.txt`, Start `gunicorn -w 2 -b 0.0.0.0:$PORT app:app`.
   - Health Check Path: `/health`
   - Instance Type: 무료(Freetier)는 일정 시간 요청이 없으면 잠들어 첫 접속이 느려질 수 있습니다. 상용 출시에는 유료 인스턴스를 권장합니다.
4. **Environment → Add Environment Variable**: `SEOUL_API_KEY` = 발급 키. (`PORT`는 Render가 자동 주입하므로 넣지 않아도 됩니다.)
5. **Create Web Service** → 배포 후 `https://<서비스명>.onrender.com` 접속 → `/health`, `/api/load`로 확인.
6. 커스텀 도메인을 쓸 경우 Settings → Custom Domains에서 연결합니다(HTTPS 자동).

### 4-2. Railway

1. <https://railway.app> 에서 **New Project → Deploy from GitHub repo** (또는 로컬에서 `railway login && railway init && railway up`).
2. 루트에 `Dockerfile`·`Procfile`이 있으므로 별도 설정 없이 빌드됩니다.
   - Start Command를 직접 지정해야 한다면 `gunicorn -w 2 -b 0.0.0.0:$PORT app:app`, 포트는 `PORT` 변수를 그대로 사용.
3. 서비스 → **Variables → New Variable**: `SEOUL_API_KEY` = 발급 키.
4. 서비스 → **Settings → Networking → Generate Domain** 으로 공개 URL 생성 → `/health` 확인.
5. Settings → Healthcheck Path `/health` 를 설정해 두면 배포 실패를 빨리 감지합니다.

### 4-3. Cloudtype

1. <https://cloudtype.io> 로그인 → **새 프로젝트 → GitHub 연동** 으로 저장소를 선택.
2. 서비스 형태를 선택
   - **Docker(Dockerfile)** 선택 시: 별도 명령 없이 `Dockerfile`로 빌드·실행됩니다.
   - **Python** 선택 시: 실행 명령 `gunicorn -w 2 -b 0.0.0.0:$PORT app:app`, 포트 `8000`(또는 `PORT` 변수 사용).
3. **환경변수**: `SEOUL_API_KEY` = 발급 키. (`PORT`는 플랫폼이 주입)
4. 배포 후 발급된 `https://<서비스>.cloudtype.app` 주소로 접속해 `/health`, `/api/load`, 화면 조회를 확인합니다.
5. 무료 플랜은 슬립/리소스 제한이 있을 수 있으므로 상용 트래픽 전에 플랜과 리전(서울 가능 시 서울 선택)을 확인합니다.

### 배포 후 확인 순서(어느 플랫폼이든)

1. `https://<주소>/health` → `{"ok":true}`
2. `https://<주소>/api/load` → `"oa12601_enabled": true`
3. `https://<주소>/api/arrivals?station=금정역` → `"ok": true`, `"by_line"`에 1호선·4호선 데이터
4. 휴대폰 브라우저에서 접속 → 2호선 역(예: 강남역) 조회 → `내선→`/`←외선` 표기, 1호선 `실시간 노선도` 제목, 최근 검색 역, `9역 전 이상 열차 ○대 보기` 토글 확인
5. 브라우저 메뉴 → **홈 화면에 추가 / 앱 설치** → standalone 창으로 열리고 아이콘·앱 이름이 `실시간 지하철`로 표시되는지 확인
6. 한 번 연 뒤 비행기 모드로 다시 열어 앱 셸이 뜨는지(오프라인 안내) 확인

---

## 5. 출시 전 필수 체크리스트

### ① 공공데이터 출처 표기 및 일일 트래픽 한도

- 화면 하단에 이미 `출처: 서울 열린데이터광장 실시간 도착정보 · 수도권 전체 노선도: Wikimedia Commons (Public Domain, 2025-06 기준)` 가 표시됩니다. 앱을 수정하거나 스토어에 낼 때도 **출처 표기를 유지**하고, 서울 열린데이터광장의 **이용약관·공공누리(출처표시 등) 조건**과 OA-12601 데이터셋의 활용 조건을 배포 전에 다시 확인하세요.
- API 출처 표기 문구는 예를 들어 `출처: 서울 열린데이터광장 서울시 지하철 실시간 열차 위치정보(OA-12601)`처럼 데이터셋 이름을 함께 적으면 더 정확합니다.
- **일일 호출 한도 주의**: 서울 열린데이터광장 안내 기준 실시간 지하철 OpenAPI는 **하루 최대 1,000건**입니다. 이 앱은 노선별로 15초 캐시를 공유하지만, 화면을 켜 둔 사용자가 있으면 **노선 1개당 하루 최대 약 5,760건**(24시간×4회/분)까지 호출할 수 있어 한도를 넘기기 쉽습니다.
  - 초기 트래픽이 적을 때는 15초 캐시 그대로 괜찮지만, 사용자가 늘면 `app.py`의 `LINE_CACHE_TTL`(현재 15초)을 30~60초로 늘리거나, 인증키 등급 상향/한도 조정을 서울 열린데이터광장에 문의하세요.
  - `ERROR-337`(이용 한도 초과)이 오면 그날은 호출이 막히므로, 배포 후에는 모니터링(플랫폼 로그 또는 헬스 체크)으로 한도 초과 여부를 확인하고, 필요하면 **노선 캐시를 더 오래 두거나 서버 측 추가 캐시(예: Redis/파일 캐시)** 를 두는 것을 검토하세요.
  - 헬스 체크(`/health`)는 API를 호출하지 않으므로 한도에 영향을 주지 않습니다.

### ② 전체 노선도 SVG 저작권 확인 / 필요 시 교체

- `static/index.html` 안에 인라인으로 들어 있는 수도권 전체 노선도 SVG는 원본 제작 시 하단 출처에 **Wikimedia Commons (Public Domain, 2025-06 기준)** 로 표기되어 있습니다.
- 배포 전에 해당 SVG의 원본 파일과 라이선스(Public Domain 여부, 저작자·출처 표기 조건)를 한 번 더 확인하고, 출처 표기(화면 하단 및 이 문서)를 유지하세요. 확인이 어렵거나 조건이 맞지 않으면 **노선도 블록만 교체**하면 됩니다(`index.html`의 `<div class="metro-img" id="metroImg">` 안 SVG, 또는 자체 제작/라이선스가 명확한 지도 이미지).
- 노선도는 앱의 필수 기능이 아니라 편의 기능이므로, 출시 일정이 급하면 노선도 모달 버튼을 숨기고 출시 후 교체하는 방법도 있습니다.

### ③ 개인정보처리방침 / 광고 연동 안내

- 현재 서버는 회원가입·로그인·결제가 없고, 사용자가 입력한 역 이름·즐겨찾기·최근 검색은 **사용자 기기 브라우저의 `localStorage`에만** 저장됩니다. 서버에는 열차 위치 응답의 15초 캐시(`cache.sqlite`)만 저장되며 개인 식별 정보를 저장하지 않습니다. 위치 권한(Geolocation)도 요청하지 않습니다.
- 그렇더라도 **상용 출시 전에는 개인정보처리방침 페이지(또는 앱 내 안내)를 준비**하는 것이 안전합니다(수집 항목 없음, 기기 저장 정보의 종류·삭제 방법, 문의처, 호스팅 서버 접속 로그 보관 사실).
- **광고(Google AdSense, AdMob 등)나 분석 도구(GA 등)를 붙인다면** 붙이기 전에: 쿠키/광고 식별자 사용 고지, 개인정보처리방침 갱신, (앱스토어 출시 시) Play **데이터 안전(Data safety)** 양식 및 iOS **App Privacy** 답변, 광고 네트워크의 동의(consent) 요구사항을 반영하세요. 광고를 붙이면 서비스워커 캐시(`sw.js`)와 충돌하지 않는지도 확인합니다(광고 스크립트는 캐시하지 않도록 cross-origin 요청은 그대로 통과시킴).

### ④ TWA / Capacitor 앱스토어 패키징 — 다음 단계

이 패키지는 PWA라서 웹 주소만으로 설치(홈 화면 추가)가 가능하고, 앱스토어 출시는 다음 단계로 진행합니다.

1. **먼저 웹 배포를 HTTPS 도메인에 완료**합니다(위 4장).
2. **Android (Play Store) — TWA(Bubblewrap 권장)**
   - `npx @bubblewrap/cli init --manifest https://<도메인>/manifest.json` → 앱 패키지(AAB) 생성
   - 도메인 소유 증명을 위해 `https://<도메인>/.well-known/assetlinks.json` 을 서버에서 제공해야 합니다(`static/.well-known/assetlinks.json`에 두고 Flask 라우트 또는 `static` 경로로 서빙).
   - Play Console: 개발자 계정, 앱 콘텐츠(개인정보처리방침 URL, 데이터 안전), 아이콘 512×512 PNG(현재 `icon.svg`를 PNG로 변환), 스크린샷, 폐쇄 테스트 요건 확인.
3. **iOS (App Store) — Capacitor 권장**
   - `npm install @capacitor/core @capacitor/cli @capacitor/ios` → `npx cap add ios` → `capacitor.config.json`의 `server.url`을 배포 도메인으로 두거나 `www`에 `static/` 파일을 복사해 번들.
   - WKWebView에서 `/api/` 요청·서비스워커·safe-area(이미 `viewport-fit=cover` 대응) 동작 확인, 개인정보 보호 매니페스트·App Privacy 답변 준비.
   - TWA는 iOS를 지원하지 않으므로 iOS는 Capacitor(또는 네이티브 래퍼)가 필요합니다.
4. **공통**: 앱 아이콘 고해상도 PNG(512/1024), 스플래시 색(`#0f172a`), 앱 이름 `실시간 지하철`, 버전 관리 전략을 정한 뒤 진행하세요.

---

## 6. 문제 해결

| 증상 | 원인/조치 |
|---|---|
| 화면에 “SEOUL_API_KEY … 설정되지 않았습니다” | 호스팅 환경변수에 `SEOUL_API_KEY`가 없거나 오타 → 환경변수 저장 후 재배포/재시작. `/api/load`의 `oa12601_enabled`로 확인 |
| “서울 열린데이터광장 실시간 정보를 잠시 불러오지 못했습니다” | 인증키 오류(`INFO-100`), 한도 초과(`ERROR-337`), 서울시 API 일시 장애. 키 상태와 도메인 로그 확인 후 잠시 뒤 재시도 |
| “‘○○’ 역은 지원 노선(1~9호선)에 없습니다” | 현재 1~9호선 구간만 지원(원본과 동일). 역 이름 확인 |
| 처음 접속이 10~50초 느림 | Render 무료 등 슬립 플랜의 콜드 스타트. 유료 인스턴스 또는 주기적 헬스 핑 사용 |
| 새 배포가 휴대폰에 바로 안 보임 | `sw.js`의 `CACHE_NAME` 버전을 `subway-live-shell-v2`처럼 올려 재배포. 화면 이동은 네트워크 우선이라 보통 새 배포가 바로 반영됩니다 |
| 서버 로그에 `OA-12601 조회 실패` | 인증키·서울시 API 상태 확인. 서버 로그에는 키 값이 출력되지 않습니다 |

---

## 7. 원본(사내 미니앱)과 달라진 점 요약

- 키 읽기: `SEOUL_API_KEY` 환경변수만 사용(파일·다른 환경변수 제거)
- 사내 상태 파일 의존 제거, 기본 역은 `DEFAULT_STATION` 환경변수(기본 안양역)
- 캐시 SQLite 위치: 기본 시스템 임시 폴더(`/tmp/subway-live-prod`)
- `maps` 보조 조회는 있는 환경에서만 사용, 없으면 한국어 안내 JSON
- 정적 파일 라우트(`/`, `/manifest.json`, `/sw.js`, `/icon.svg`), `/health` 추가
- `index.html`: PWA 메타태그·서비스워커 등록 추가, API 호출 경로를 `/api/arrivals`로 명시
- 1~9호선 OA-12601 조회·파싱, 15초 캐시, 2호선 내선/외선, 1호선 경부·경인 분기, 노선도 생성 로직은 원본 그대로 유지
