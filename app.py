"""실시간 지하철 — 외부 배포용 독립 실행 서버.

환경변수
- SEOUL_API_KEY : 서울 열린데이터광장 OA-12601(realtimePosition) 인증키 (필수, 코드/파일에 하드코딩 금지)
- PORT          : 서버 포트 (기본 8000)
- DATA_DIR      : 15초 캐시 SQLite 저장 위치 (기본 시스템 임시 폴더)
- DEFAULT_STATION : 첫 화면 기본 역 (기본 안양역)

실행
- 개발: python3 app.py
- 운영: gunicorn -w 2 -b 0.0.0.0:${PORT:-8000} app:app
"""

import json
import os
import re
import shutil
import sqlite3
import subprocess
import tempfile
import time
import urllib.parse
import urllib.request
from datetime import datetime, timezone, timedelta
from flask import Flask, jsonify, request, send_from_directory

app = Flask(__name__, static_folder="static", static_url_path="/static")

KST = timezone(timedelta(hours=9))
BASE_DIR = os.path.dirname(os.path.abspath(__file__))
STATIC_DIR = os.path.join(BASE_DIR, "static")
DATA_DIR = os.environ.get("DATA_DIR") or os.path.join(tempfile.gettempdir(), "subway-live-prod")
try:
    os.makedirs(DATA_DIR, exist_ok=True)
except Exception:
    pass
DB_PATH = os.path.join(DATA_DIR, "cache.sqlite")
LINE_CACHE_TTL = 15  # Cache OA-12601 full-line train positions for 15s
FALLBACK_CACHE_TTL = 20


def _port() -> int:
    try:
        return int(os.environ.get("PORT", "8000"))
    except (TypeError, ValueError):
        return 8000

LINE_ID_TO_NAME = {
    "1001": "1호선",
    "1002": "2호선",
    "1003": "3호선",
    "1004": "4호선",
    "1005": "5호선",
    "1006": "6호선",
    "1007": "7호선",
    "1008": "8호선",
    "1009": "9호선",
    "1032": "GTX-A",
    "1063": "경의중앙선",
    "1065": "공항철도",
    "1067": "경춘선",
    "1075": "수인분당선",
    "1077": "신분당선",
    "1081": "경강선",
    "1092": "우이신설선",
    "1093": "서해선",
    "1094": "신림선",
}

LINE_NAME_TO_ID = {v: k for k, v in LINE_ID_TO_NAME.items()}

PRESET_STATIONS = [
    {"station": "안양역", "label": "안양"},
    {"station": "금정역", "label": "금정"},
    {"station": "영등포역", "label": "영등포"},
    {"station": "서울역", "label": "서울"},
    {"station": "동인천역", "label": "동인천"},
    {"station": "신도림역", "label": "신도림"},
    {"station": "강남역", "label": "강남"},
    {"station": "사당역", "label": "사당"},
]

# Verified station corridors (ordered 상행/북쪽 -> 하행/남쪽)
LINE_1_GYEONGBU = [
    "연천", "전곡", "청산", "소요산", "동두천", "보산", "동두천중앙", "지행", "덕정", "덕계",
    "양주", "녹양", "가능", "의정부", "회룡", "망월사", "도봉산", "도봉", "방학", "창동",
    "녹천", "월계", "광운대", "석계", "신이문", "외대앞", "회기", "청량리", "제기동", "신설동",
    "동묘앞", "동대문", "종로5가", "종로3가", "종각", "시청", "서울", "남영", "용산", "노량진",
    "대방", "신길", "영등포", "신도림", "구로", "가산디지털단지", "독산", "금천구청", "석수", "관악",
    "안양", "명학", "금정", "군포", "당정", "의왕", "성균관대", "화서", "수원", "세류",
    "병점", "세마", "오산대", "오산", "진위", "송탄", "서정리", "평택지제", "평택", "성환",
    "직산", "두정", "천안", "봉명", "쌍용", "아산", "탕정", "배방", "온양온천", "신창",
]

LINE_1_GYEONGIN = [
    "연천", "전곡", "청산", "소요산", "동두천", "보산", "동두천중앙", "지행", "덕정", "덕계",
    "양주", "녹양", "가능", "의정부", "회룡", "망월사", "도봉산", "도봉", "방학", "창동",
    "녹천", "월계", "광운대", "석계", "신이문", "외대앞", "회기", "청량리", "제기동", "신설동",
    "동묘앞", "동대문", "종로5가", "종로3가", "종각", "시청", "서울", "남영", "용산", "노량진",
    "대방", "신길", "영등포", "신도림", "구로", "구일", "개봉", "오류동",
    "온수", "역곡", "소사", "부천", "중동", "송내", "부개", "부평", "백운", "동암",
    "간석", "주안", "도화", "제물포", "도원", "동인천", "인천",
]

LINE_4 = [
    "진접", "오남", "풍양", "별내별가람", "불암산", "상계", "노원", "창동", "쌍문", "수유",
    "미아", "미아사거리", "길음", "성신여대입구", "한성대입구", "혜화", "동대문", "동대문역사문화공원",
    "충무로", "명동", "회현", "서울", "숙대입구", "삼각지", "신용산", "이촌", "동작", "총신대입구",
    "사당", "남태령", "선바위", "경마공원", "대공원", "과천", "정부과천청사", "과천정보타운",
    "인덕원", "평촌", "범계", "금정", "산본", "수리산", "대야미", "반월", "상록수", "한대앞",
    "중앙", "고잔", "초지", "안산", "신길온천", "정왕", "오이도",
]

LINE_2_LOOP = [
    "시청", "을지로입구", "을지로3가", "을지로4가", "동대문역사문화공원", "신당", "상왕십리", "왕십리",
    "한양대", "뚝섬", "성수", "건대입구", "구의", "강변", "잠실나루", "잠실", "잠실새내", "종합운동장",
    "삼성", "선릉", "역삼", "강남", "교대", "서초", "방배", "사당", "낙성대", "서울대입구", "봉천",
    "신림", "신대방", "구로디지털단지", "대림", "신도림", "문래", "영등포구청", "당산", "합정",
    "홍대입구", "신촌", "이대", "아현", "충정로",
]

LINE_3 = [
    "대화", "주엽", "정발산", "마두", "백석", "대곡", "화정", "원당", "원흥", "삼송", "지축",
    "구파발", "연신내", "불광", "녹번", "홍제", "무악재", "독립문", "경복궁", "안국", "종로3가",
    "을지로3가", "충무로", "동대입구", "약수", "금호", "옥수", "압구정", "신사", "잠원",
    "고속터미널", "교대", "남부터미널", "양재", "매봉", "도곡", "대치", "학여울", "대청",
    "일원", "수서", "가락시장", "경찰병원", "오금",
]

LINE_5_MAIN = [
    "방화", "개화산", "김포공항", "송정", "마곡", "발산", "우장산", "화곡", "까치산", "신정",
    "목동", "오목교", "양평", "영등포구청", "영등포시장", "신길", "여의도", "여의나루", "마포",
    "공덕", "애오개", "충정로", "서대문", "광화문", "종로3가", "을지로4가", "동대문역사문화공원",
    "청구", "신금호", "행당", "왕십리", "마장", "답십리", "장한평", "군자", "아차산", "광나루",
    "천호", "강동", "길동", "굽은다리", "명일", "고덕", "상일동", "강일", "미사", "하남풍산",
    "하남시청", "하남검단산",
]

LINE_5_MACHEON = [
    "천호", "강동", "둔촌동", "올림픽공원", "방이", "오금", "개롱", "거여", "마천",
]

LINE_6 = [
    "응암", "역촌", "불광", "독바위", "연신내", "구산", "새절", "증산", "디지털미디어시티",
    "월드컵경기장", "마포구청", "망원", "합정", "상수", "광흥창", "대흥", "공덕", "효창공원앞",
    "삼각지", "녹사평", "이태원", "한강진", "버티고개", "약수", "청구", "신당", "동묘앞",
    "창신", "보문", "안암", "고려대", "월곡", "상월곡", "돌곶이", "석계", "태릉입구",
    "화랑대", "봉화산", "신내",
]

LINE_7 = [
    "장암", "도봉산", "수락산", "마들", "노원", "중계", "하계", "공릉", "태릉입구", "먹골",
    "중화", "상봉", "면목", "사가정", "용마산", "중곡", "군자", "어린이대공원", "건대입구",
    "자양", "청담", "강남구청", "학동", "논현", "반포", "고속터미널", "내방", "총신대입구",
    "남성", "숭실대입구", "상도", "장승배기", "신대방삼거리", "보라매", "신풍", "대림",
    "남구로", "가산디지털단지", "철산", "광명사거리", "천왕", "온수", "까치울",
    "부천종합운동장", "춘의", "신중동", "상동", "삼산체육관", "굴포천", "부평구청", "산곡", "석남",
]

LINE_8 = [
    "별내", "다산", "동구릉", "구리", "장자호수공원", "암사역사공원", "암사", "천호",
    "강동구청", "몽촌토성", "잠실", "석촌", "송파", "가락시장", "문정", "장지", "복정",
    "남위례", "산성", "남한산성입구", "단대오거리", "신흥", "수진", "모란",
]

LINE_9 = [
    "개화", "김포공항", "공항시장", "신방화", "마곡나루", "양천향교", "가양", "증미", "등촌",
    "염창", "신목동", "선유도", "당산", "국회의사당", "여의도", "샛강", "노량진", "노들",
    "흑석", "동작", "구반포", "신반포", "고속터미널", "사평", "신논현", "언주", "선정릉",
    "삼성중앙", "봉은사", "종합운동장", "삼전", "석촌고분", "석촌", "송파나루", "한성백제",
    "올림픽공원", "둔촌오륜", "중앙보훈병원",
]

STATION_CORRIDORS = {
    "1호선": (LINE_1_GYEONGBU, LINE_1_GYEONGIN),
    "2호선": (LINE_2_LOOP,),
    "3호선": (LINE_3,),
    "4호선": (LINE_4,),
    "5호선": (LINE_5_MAIN, LINE_5_MACHEON),
    "6호선": (LINE_6,),
    "7호선": (LINE_7,),
    "8호선": (LINE_8,),
    "9호선": (LINE_9,),
}

TRAIN_STTUS_LABEL = {
    "0": "진입",
    "1": "도착",
    "2": "출발",
    "3": "전역 출발",
}

def _read_api_key() -> str:
    """서울 열린데이터광장 인증키는 환경변수 SEOUL_API_KEY에서만 읽는다."""
    return os.environ.get("SEOUL_API_KEY", "").strip()


def _unavailable_payload(station: str, st_clean: str, message: str, code: str = "UNAVAILABLE"):
    """키 미설정/조회 실패 시 크래시 대신 프런트엔드가 그대로 보여 줄 수 있는 안내 JSON."""
    return {
        "ok": False,
        "error": message,
        "code": code,
        "station": station,
        "station_clean": st_clean,
        "lines": [],
        "by_line": {},
        "maps": {},
        "maps_branch": {},
        "supplement_note": "",
        "availability": "unavailable",
        "excluded_stale": 0,
        "fetched_at_kst": datetime.now(KST).strftime("%H:%M:%S"),
        "source": "Seoul Open Data OA-12601 (realtimePosition · 전체 노선)",
        "source_url": "https://data.seoul.go.kr/dataList/OA-12601/A/1/datasetView.do",
        "address": "",
        "cached": False,
    }

def _clean_st_name(name: str):
    s = (name or "").strip()
    s = re.sub(r"\(.*?\)", "", s).strip()
    if s.endswith("역") and len(s) > 1:
        s = s[:-1]
    if s == "이수":
        return "총신대입구"
    return s

def _normalize_station(name: str):
    s = (name or "").strip()
    if not s:
        return "안양역"
    if not s.endswith("역"):
        s += "역"
    return s

def _get_db():
    conn = sqlite3.connect(DB_PATH, timeout=5)
    conn.execute(
        "CREATE TABLE IF NOT EXISTS cache (key TEXT PRIMARY KEY, ts REAL, payload TEXT)"
    )
    return conn

def _format_obs_time(obs: str):
    if not obs:
        return ""
    s = obs.strip()
    if re.match(r"^\d{4}-\d{2}-\d{2} \d{2}:\d{2}:\d{2}$", s):
        return s.split(" ", 1)[1]
    try:
        dt = datetime.fromisoformat(s.replace("Z", "+00:00")).astimezone(KST)
        return dt.strftime("%H:%M:%S")
    except Exception:
        return s

def _parse_stops_away(msg: str):
    if not msg:
        return None
    if "도착" in msg and "전역" not in msg:
        return 0
    if "진입" in msg and "전역" not in msg:
        return 0.2
    if "출발" in msg and "전역" not in msg:
        return 0.5
    if "전역 도착" in msg or "전역 진입" in msg or "전역 출발" in msg:
        return 1
    m = re.search(r"\[(\d+)\]", msg)
    if m:
        return int(m.group(1))
    m2 = re.search(r"(\d+)\s*번째\s*전역", msg)
    if m2:
        return int(m2.group(1))
    if "전역" in msg:
        return 1
    return None

def _parse_current_station(msg: str):
    if not msg:
        return ""
    m = re.search(r"\(([^)]+)\)", msg)
    return _clean_st_name(m.group(1)) if m else ""

GYEONGBU_SHARED_STATIONS = ("서울", "남영", "용산", "노량진", "대방", "신길", "영등포", "신도림", "구로")

def _is_gyeongin_dest(dest: str) -> bool:
    d = (dest or "").strip()
    return any(k in d for k in ("인천", "동인천", "부평", "주안", "부천", "송내", "역곡", "오류동", "개봉", "구일", "구로"))

def _is_gyeongbu_dest(dest: str) -> bool:
    d = (dest or "").strip()
    return any(k in d for k in ("천안", "병점", "신창", "서동탄", "수원", "평택", "오산", "두정", "광명"))

def _is_priority_cheonan_byeongjeom(dest: str) -> bool:
    d = (dest or "").strip()
    return any(k in d for k in ("천안", "병점", "신창", "서동탄"))

def _lines_for_station(st_clean: str):
    matched = []
    for ln, corridors in STATION_CORRIDORS.items():
        if any(st_clean in cor for cor in corridors):
            matched.append(ln)
    return matched

def _pick_corridor(line_name: str, st_clean: str, items: list):
    """Return (stations_list, center_idx, is_loop, corridor_ok) for ±7 window."""
    if line_name == "1호선":
        if st_clean in LINE_1_GYEONGIN and st_clean not in LINE_1_GYEONGBU:
            return (LINE_1_GYEONGIN, LINE_1_GYEONGIN.index(st_clean), False, True)
        if st_clean in LINE_1_GYEONGBU:
            return (LINE_1_GYEONGBU, LINE_1_GYEONGBU.index(st_clean), False, True)
    elif line_name == "4호선":
        if st_clean in LINE_4:
            return (LINE_4, LINE_4.index(st_clean), False, True)
    elif line_name == "2호선":
        if st_clean in LINE_2_LOOP:
            return (LINE_2_LOOP, LINE_2_LOOP.index(st_clean), True, True)
    elif line_name == "3호선":
        if st_clean in LINE_3:
            return (LINE_3, LINE_3.index(st_clean), False, True)
    elif line_name == "5호선":
        if st_clean in LINE_5_MACHEON and st_clean not in ("천호", "강동"):
            return (LINE_5_MACHEON, LINE_5_MACHEON.index(st_clean), False, True)
        if st_clean in LINE_5_MAIN:
            return (LINE_5_MAIN, LINE_5_MAIN.index(st_clean), False, True)
    elif line_name == "6호선":
        if st_clean in LINE_6:
            return (LINE_6, LINE_6.index(st_clean), False, True)
    elif line_name == "7호선":
        if st_clean in LINE_7:
            return (LINE_7, LINE_7.index(st_clean), False, True)
    elif line_name == "8호선":
        if st_clean in LINE_8:
            return (LINE_8, LINE_8.index(st_clean), False, True)
    elif line_name == "9호선":
        if st_clean in LINE_9:
            return (LINE_9, LINE_9.index(st_clean), False, True)
    return ([], -1, False, False)

def _build_line_map(line_name: str, st_clean: str, line_items: list, force_branch: str = ""):
    """Build ±7 stations around center station and place live trains on nodes."""
    radius = 7
    if line_name == "1호선" and force_branch == "gyeongin" and st_clean in LINE_1_GYEONGIN:
        corridor, center_idx, is_loop, ok = (LINE_1_GYEONGIN, LINE_1_GYEONGIN.index(st_clean), False, True)
    elif line_name == "1호선" and force_branch == "gyeongbu" and st_clean in LINE_1_GYEONGBU:
        corridor, center_idx, is_loop, ok = (LINE_1_GYEONGBU, LINE_1_GYEONGBU.index(st_clean), False, True)
    else:
        corridor, center_idx, is_loop, ok = _pick_corridor(line_name, st_clean, line_items)

    if ok:
        if is_loop:
            n = len(corridor)
            nodes = []
            for offset in range(-radius, radius + 1):
                name = corridor[(center_idx + offset) % n]
                nodes.append({
                    "offset": offset,
                    "name": name,
                    "is_center": offset == 0,
                    "up_trains": [],
                    "down_trains": [],
                })
        else:
            start = max(0, center_idx - radius)
            end = min(len(corridor) - 1, center_idx + radius)
            nodes = []
            for idx in range(start, end + 1):
                nodes.append({
                    "offset": idx - center_idx,
                    "name": corridor[idx],
                    "is_center": idx == center_idx,
                    "up_trains": [],
                    "down_trains": [],
                })
        name_to_node = {nd["name"]: nd for nd in nodes}

        for t in line_items:
            direction = t.get("direction") or ""
            is_up = ("상" in direction) or ("내" in direction)
            cur = t.get("current_station") or ""
            stops = t.get("stops_away")
            placed = False

            train_badge = {
                "destination": t.get("destination") or "",
                "train_type": t.get("train_type") or "일반",
                "message": t.get("message") or "",
                "observed_at": t.get("observed_at") or "",
                "stops_away": stops,
                "direction": direction,
                "is_gyeongbu": bool(t.get("is_gyeongbu")),
                "train_no": t.get("train_no") or "",
                "last_car": bool(t.get("last_car")),
            }

            if cur and cur in name_to_node:
                target = name_to_node[cur]
                if is_up:
                    target["up_trains"].append(train_badge)
                else:
                    target["down_trains"].append(train_badge)
                placed = True
            elif cur and cur not in corridor:
                placed = False
            elif stops is not None and 0 <= stops <= radius:
                r_stops = int(round(stops))
                off = (-r_stops if is_up else r_stops) if line_name == "2호선" else (r_stops if is_up else -r_stops)
                match = next((nd for nd in nodes if nd["offset"] == off), None)
                if match:
                    if is_up:
                        match["up_trains"].append(train_badge)
                    else:
                        match["down_trains"].append(train_badge)
                    placed = True
            t["on_map"] = placed
        return {"mode": "corridor", "line": line_name, "nodes": nodes}

    # Fallback for lines without hardcoded corridor: relative ±7 slots
    nodes = []
    for off in range(-radius, radius + 1):
        label = st_clean if off == 0 else (f"-{abs(off)}역" if off < 0 else f"+{off}역")
        nodes.append({
            "offset": off,
            "name": label,
            "is_center": off == 0,
            "up_trains": [],
            "down_trains": [],
        })
    for t in line_items:
        stops = t.get("stops_away")
        if stops is None or stops > radius:
            continue
        direction = t.get("direction") or ""
        is_up = ("상" in direction) or ("내" in direction)
        r_stops = int(round(stops))
        off = r_stops if is_up else -r_stops
        node = next((nd for nd in nodes if nd["offset"] == off), None)
        if node:
            cur = t.get("current_station") or ""
            if cur and off != 0 and node["name"].endswith("역"):
                node["name"] = cur
            badge = {
                "destination": t.get("destination") or "",
                "train_type": t.get("train_type") or "일반",
                "message": t.get("message") or "",
                "observed_at": t.get("observed_at") or "",
                "stops_away": stops,
                "direction": direction,
            }
            if is_up:
                node["up_trains"].append(badge)
            else:
                node["down_trains"].append(badge)
    return {"mode": "relative", "line": line_name, "nodes": nodes}

def _fetch_line_positions(line_name: str, api_key: str, force: bool = False):
    """Fetch ALL live trains on a line from Seoul Open Data OA-12601 (realtimePosition)."""
    cache_key = f"POS|{line_name}"
    now = time.time()
    if not force:
        try:
            conn = _get_db()
            row = conn.execute("SELECT ts, payload FROM cache WHERE key = ?", (cache_key,)).fetchone()
            conn.close()
            if row and (now - row[0]) < LINE_CACHE_TTL:
                return json.loads(row[1]), True
        except Exception:
            pass

    url = (
        f"http://swopenapi.seoul.go.kr/api/subway/{urllib.parse.quote(api_key)}"
        f"/json/realtimePosition/0/200/{urllib.parse.quote(line_name)}"
    )
    req = urllib.request.Request(url, headers={"User-Agent": "SubwayLive/2.0"})
    with urllib.request.urlopen(req, timeout=6) as resp:
        raw = json.loads(resp.read().decode("utf-8"))

    err = raw.get("errorMessage") or {}
    if str(err.get("status")) != "200" or err.get("code") != "INFO-000":
        raise RuntimeError(err.get("message") or f"OA-12601 오류 ({err.get('code')})")

    lst = raw.get("realtimePositionList") or []
    try:
        conn = _get_db()
        conn.execute(
            "REPLACE INTO cache (key, ts, payload) VALUES (?, ?, ?)",
            (cache_key, now, json.dumps(lst, ensure_ascii=False)),
        )
        conn.commit()
        conn.close()
    except Exception:
        pass
    return lst, False

def _build_from_oa12601(station: str, st_clean: str, lines: list, api_key: str, force: bool = False):
    by_line = {}
    total_trains = 0
    any_cached = False
    for ln in lines:
        raw_trains, was_cached = _fetch_line_positions(ln, api_key, force=force)
        if was_cached:
            any_cached = True
        total_trains += len(raw_trains)
        line_id = LINE_NAME_TO_ID.get(ln, "")

        # Choose primary corridor for distance calculation
        corridor, center_idx, is_loop, ok = _pick_corridor(ln, st_clean, [])
        # Deduplicate by trainNo (keep latest recptnDt when Seoul API returns duplicate rows)
        deduped = {}
        for tr in raw_trains:
            tno = str(tr.get("trainNo") or "").strip()
            if not tno:
                deduped[f"_anon_{len(deduped)}"] = tr
                continue
            prev = deduped.get(tno)
            if not prev or (tr.get("recptnDt") or "") >= (prev.get("recptnDt") or ""):
                deduped[tno] = tr
        items = []
        now_kst = datetime.now(KST).replace(tzinfo=None)
        for tr in deduped.values():
            raw_dt = (tr.get("recptnDt") or "").strip()
            is_stale_obs = False
            if raw_dt:
                try:
                    obs_dt = datetime.strptime(raw_dt[:19], "%Y-%m-%d %H:%M:%S")
                    if (now_kst - obs_dt).total_seconds() > 180:
                        is_stale_obs = True
                except Exception:
                    pass
            if is_stale_obs:
                continue
            cur_st = _clean_st_name(tr.get("statnNm") or "")
            dest = _clean_st_name(tr.get("statnTnm") or "")
            updn = str(tr.get("updnLine") or "")
            sttus_code = str(tr.get("trainSttus") or "")
            sttus_lbl = TRAIN_STTUS_LABEL.get(sttus_code, "운행중")
            direct_code = str(tr.get("directAt") or "0")
            train_type = "특급" if direct_code == "7" else ("급행" if direct_code == "1" else "일반")
            last_car = str(tr.get("lstcarAt") or "0") == "1"
            obs_time = _format_obs_time(tr.get("recptnDt") or "")
            train_no = str(tr.get("trainNo") or "")

            if ln == "2호선":
                direction = "내선" if updn == "0" else "외선"
                is_up = updn == "0"
            else:
                direction = "상행" if updn == "0" else "하행"
                is_up = updn == "0"

            # Branch classification for Line 1
            is_gb = False
            is_gi = False
            if ln == "1호선":
                is_gb = _is_gyeongbu_dest(dest) or (cur_st in LINE_1_GYEONGBU and cur_st not in GYEONGBU_SHARED_STATIONS and cur_st not in LINE_1_GYEONGIN)
                is_gi = _is_gyeongin_dest(dest) or (cur_st in LINE_1_GYEONGIN and cur_st not in GYEONGBU_SHARED_STATIONS and cur_st not in LINE_1_GYEONGBU)
                # Disambiguate shared-trunk trains strictly by destination
                if _is_gyeongbu_dest(dest):
                    is_gb, is_gi = True, False
                elif _is_gyeongin_dest(dest):
                    is_gb, is_gi = False, True

            # Choose matching corridor for distance
            calc_cor = corridor
            calc_center = center_idx
            if ln == "1호선":
                if is_gi and st_clean in LINE_1_GYEONGIN and cur_st in LINE_1_GYEONGIN:
                    calc_cor = LINE_1_GYEONGIN
                    calc_center = LINE_1_GYEONGIN.index(st_clean)
                elif is_gb and st_clean in LINE_1_GYEONGBU and cur_st in LINE_1_GYEONGBU:
                    calc_cor = LINE_1_GYEONGBU
                    calc_center = LINE_1_GYEONGBU.index(st_clean)

            stops_away = None
            passed = False
            if ok and cur_st in calc_cor:
                cur_idx = calc_cor.index(cur_st)
                if is_loop:
                    n = len(calc_cor)
                    stops_away = (calc_center - cur_idx) % n if is_up else (cur_idx - calc_center) % n
                    if stops_away > n // 2:
                        passed = True
                else:
                    # Skip short-turn trains that terminate BEFORE reaching the queried station
                    if dest in calc_cor:
                        dest_idx = calc_cor.index(dest)
                        if is_up and dest_idx > calc_center:
                            continue
                        if (not is_up) and dest_idx < calc_center:
                            continue
                    # North -> South ordering:
                    # 상행 moves south -> north (idx decreases): approaching when cur_idx >= center_idx
                    # 하행 moves north -> south (idx increases): approaching when cur_idx <= center_idx
                    diff = (cur_idx - calc_center) if is_up else (calc_center - cur_idx)
                    stops_away = diff
                    if diff < 0:
                        passed = True

            # Readable message
            if stops_away == 0:
                msg = f"{cur_st} {sttus_lbl}"
            elif stops_away is not None and stops_away > 0:
                msg = f"{cur_st} {sttus_lbl} · {stops_away}역 전"
            elif stops_away is not None and stops_away < 0:
                msg = f"{cur_st} {sttus_lbl} · {abs(stops_away)}역 통과"
            else:
                msg = f"{cur_st} {sttus_lbl}"

            if last_car:
                msg += " (막차)"

            # Keep relevant trains within ±25 stops and skip off-corridor trains (e.g., Gyeongin branch for Anyang)
            if ln == "1호선" and stops_away is None:
                continue
            if stops_away is not None and (stops_away > 25 or stops_away < -15):
                continue

            next_stop = ""
            if ln == "1호선" and not is_up:
                if is_gb:
                    next_stop = "천안·서동탄 방면 (경부선)"
                elif is_gi:
                    next_stop = "인천 방면 (경인선)"

            items.append({
                "station": st_clean,
                "line_id": line_id,
                "line": ln,
                "direction": direction,
                "destination": dest,
                "next_stop": next_stop,
                "train_type": train_type,
                "message": msg,
                "stops_away": stops_away,
                "current_station": cur_st,
                "observed_at": obs_time,
                "is_gyeongbu": is_gb,
                "is_gyeongin": is_gi,
                "from_supplement": False,
                "passed": passed,
                "train_no": train_no,
                "last_car": last_car,
            })

        by_line[ln] = items

    maps = {}
    maps_branch = {}
    for ln in sorted(by_line.keys()):
        if ln == "1호선":
            by_line[ln].sort(
                key=lambda x: (
                    0 if x["direction"] == "상행" else 1,
                    0 if (x["stops_away"] is not None and x["stops_away"] >= 0) else 1,
                    abs(x["stops_away"]) if x["stops_away"] is not None else 999,
                    0 if _is_priority_cheonan_byeongjeom(x["destination"]) else 1,
                    x["destination"],
                )
            )
            gb_items = [x for x in by_line[ln] if x["direction"] == "상행" or x.get("is_gyeongbu")]
            gi_items = [x for x in by_line[ln] if x["direction"] == "상행" or x.get("is_gyeongin")]
            maps_branch["gyeongbu"] = _build_line_map(ln, st_clean, gb_items, force_branch="gyeongbu")
            maps_branch["gyeongin"] = _build_line_map(ln, st_clean, gi_items, force_branch="gyeongin")
        else:
            by_line[ln].sort(
                key=lambda x: (
                    x["direction"],
                    0 if (x["stops_away"] is not None and x["stops_away"] >= 0) else 1,
                    abs(x["stops_away"]) if x["stops_away"] is not None else 999,
                    x["destination"],
                )
            )
        maps[ln] = _build_line_map(ln, st_clean, by_line[ln])

    note = ""

    return {
        "ok": True,
        "station": station,
        "station_clean": st_clean,
        "lines": sorted(by_line.keys()),
        "by_line": by_line,
        "maps": maps,
        "maps_branch": maps_branch,
        "supplement_note": note,
        "availability": "live",
        "excluded_stale": 0,
        "total_line_trains": total_trains,
        "fetched_at_kst": datetime.now(KST).strftime("%H:%M:%S"),
        "source": "Seoul Open Data OA-12601 (realtimePosition · 전체 노선)",
        "source_url": "https://data.seoul.go.kr/dataList/OA-12601/A/1/datasetView.do",
        "address": "",
        "cached": any_cached,
    }

def _fetch_arrivals_fallback(station: str, force: bool = False):
    """Fallback using maps arrivals (OA-12764) for lines outside 1-9.

    외부 호스팅 서버에는 `maps` 명령이 없을 수 있으므로, 없으면 안내 JSON을 돌려준다.
    """
    st_clean = _clean_st_name(station)
    if not shutil.which("maps"):
        return _unavailable_payload(
            station,
            st_clean,
            "이 서버에는 서울 열린데이터광장 인증키(SEOUL_API_KEY)가 설정되지 않았습니다. "
            "호스팅 환경변수에 SEOUL_API_KEY를 등록한 뒤 다시 시도해 주세요.",
            code="SEOUL_API_KEY_MISSING",
        )
    cache_key = f"ALL|{station}"
    now = time.time()

    if not force:
        try:
            conn = _get_db()
            row = conn.execute("SELECT ts, payload FROM cache WHERE key = ?", (cache_key,)).fetchone()
            conn.close()
            if row and (now - row[0]) < FALLBACK_CACHE_TTL:
                data = json.loads(row[1])
                data["cached"] = True
                return data
        except Exception:
            pass

    cmd = ["maps", "arrivals", "--at", station, "--mode", "subway", "--country", "KR"]
    proc = subprocess.run(cmd, capture_output=True, text=True, timeout=8, check=False)
    raw = json.loads(proc.stdout) if proc.stdout.strip() else {}
    if not raw.get("ok"):
        return {
            "ok": False,
            "error": raw.get("message") or "해당 역의 실시간 정보를 찾지 못했습니다.",
            "station": station,
            "lines": [],
            "by_line": {},
            "maps": {},
        }

    d = raw.get("data") or {}
    groups = d.get("groups") or []
    by_line = {}
    for g in groups:
        line_id = str(g.get("line_id") or "")
        line_name = LINE_ID_TO_NAME.get(line_id, f"노선 {line_id}" if line_id else "기타")
        direction = g.get("direction") or "방면"
        dest_next = g.get("destination_and_next_stop") or ""
        next_stop = dest_next.split(" - ", 1)[1].strip() if " - " in dest_next else ""
        by_line.setdefault(line_name, [])
        for a in g.get("arrivals") or []:
            msg = a.get("message") or ""
            by_line[line_name].append({
                "station": g.get("station") or st_clean,
                "line_id": line_id,
                "line": line_name,
                "direction": direction,
                "destination": a.get("destination") or "",
                "next_stop": next_stop,
                "train_type": a.get("train_type") or "일반",
                "message": msg,
                "stops_away": _parse_stops_away(msg),
                "current_station": _parse_current_station(msg),
                "observed_at": _format_obs_time(a.get("observed_at") or ""),
                "is_gyeongbu": (line_name == "1호선") and _is_gyeongbu_dest(a.get("destination") or ""),
                "is_gyeongin": (line_name == "1호선") and _is_gyeongin_dest(a.get("destination") or ""),
                "from_supplement": False,
            })

    # Always keep every known line for interchange stations so the line picker never disappears late at night
    for ln in _lines_for_station(st_clean):
        by_line.setdefault(ln, [])

    lines = sorted(by_line.keys())
    maps = {}
    for ln in lines:
        by_line[ln].sort(
            key=lambda x: (x["direction"], 999 if x["stops_away"] is None else x["stops_away"], x["destination"])
        )
        maps[ln] = _build_line_map(ln, st_clean, by_line[ln])

    result = {
        "ok": True,
        "station": station,
        "station_clean": st_clean,
        "lines": lines,
        "by_line": by_line,
        "maps": maps,
        "maps_branch": {},
        "supplement_note": "",
        "availability": d.get("availability") or "unknown",
        "excluded_stale": d.get("excluded_stale") or 0,
        "fetched_at_kst": datetime.now(KST).strftime("%H:%M:%S"),
        "source": d.get("source") or "Seoul Open Data (OA-12764 fallback)",
        "source_url": d.get("source_url") or "",
        "address": (d.get("query_place") or {}).get("address") or "",
        "cached": False,
    }
    try:
        conn = _get_db()
        conn.execute(
            "REPLACE INTO cache (key, ts, payload) VALUES (?, ?, ?)",
            (cache_key, now, json.dumps(result, ensure_ascii=False)),
        )
        conn.commit()
        conn.close()
    except Exception:
        pass
    return result

def _fetch_arrivals(station: str, force: bool = False):
    station = _normalize_station(station)
    st_clean = _clean_st_name(station)
    api_key = _read_api_key()
    matched_lines = _lines_for_station(st_clean)
    upstream_error = False

    if api_key and matched_lines:
        try:
            return _build_from_oa12601(station, st_clean, matched_lines, api_key, force=force)
        except Exception as exc:
            upstream_error = True
            app.logger.warning("OA-12601 조회 실패(%s): %s", type(exc).__name__, exc)

    # 로컬 개발 환경에 `maps` 명령이 있으면 기존 보조 조회를 그대로 사용한다.
    if shutil.which("maps"):
        try:
            return _fetch_arrivals_fallback(station, force=force)
        except Exception as exc:
            app.logger.warning("보조 조회 실패(%s): %s", type(exc).__name__, exc)

    if not api_key:
        return _unavailable_payload(
            station,
            st_clean,
            "서울 열린데이터광장 실시간 지하철 인증키(SEOUL_API_KEY)가 설정되지 않았습니다. "
            "호스팅 환경변수에 SEOUL_API_KEY를 등록한 뒤 다시 시도해 주세요.",
            code="SEOUL_API_KEY_MISSING",
        )
    if not matched_lines:
        return _unavailable_payload(
            station,
            st_clean,
            f"'{st_clean}' 역은 지원 노선(1~9호선)에 없습니다. 다른 역 이름으로 검색해 주세요.",
            code="STATION_NOT_SUPPORTED",
        )
    return _unavailable_payload(
        station,
        st_clean,
        "서울 열린데이터광장 실시간 정보를 잠시 불러오지 못했습니다. 잠시 후 다시 시도해 주세요.",
        code="UPSTREAM_ERROR" if upstream_error else "UNAVAILABLE",
    )

def _read_state_selection():
    return _normalize_station(os.environ.get("DEFAULT_STATION", "안양역"))

def _all_lines_payload():
    return [
        {"line": "1호선", "label": "1호선 경부", "stations": LINE_1_GYEONGBU},
        {"line": "1호선", "label": "1호선 경인", "stations": LINE_1_GYEONGIN},
        {"line": "2호선", "label": "2호선", "stations": LINE_2_LOOP},
        {"line": "3호선", "label": "3호선", "stations": LINE_3},
        {"line": "4호선", "label": "4호선", "stations": LINE_4},
        {"line": "5호선", "label": "5호선 본선", "stations": LINE_5_MAIN},
        {"line": "5호선", "label": "5호선 마천", "stations": LINE_5_MACHEON},
        {"line": "6호선", "label": "6호선", "stations": LINE_6},
        {"line": "7호선", "label": "7호선", "stations": LINE_7},
        {"line": "8호선", "label": "8호선", "stations": LINE_8},
        {"line": "9호선", "label": "9호선", "stations": LINE_9},
    ]

@app.after_request
def _security_headers(resp):
    resp.headers.setdefault("X-Content-Type-Options", "nosniff")
    resp.headers.setdefault("Referrer-Policy", "strict-origin-when-cross-origin")
    return resp


@app.get("/")
def index():
    resp = send_from_directory(STATIC_DIR, "index.html", mimetype="text/html")
    resp.headers["Cache-Control"] = "no-cache"
    return resp


@app.get("/manifest.json")
def manifest():
    resp = send_from_directory(STATIC_DIR, "manifest.json", mimetype="application/manifest+json")
    resp.headers["Cache-Control"] = "public, max-age=3600"
    return resp


@app.get("/sw.js")
def service_worker():
    resp = send_from_directory(STATIC_DIR, "sw.js", mimetype="application/javascript")
    resp.headers["Cache-Control"] = "no-cache"
    resp.headers["Service-Worker-Allowed"] = "/"
    return resp


@app.get("/icon.svg")
def icon():
    resp = send_from_directory(STATIC_DIR, "icon.svg", mimetype="image/svg+xml")
    resp.headers["Cache-Control"] = "public, max-age=86400"
    return resp


@app.get("/favicon.ico")
def favicon():
    return send_from_directory(STATIC_DIR, "icon.svg", mimetype="image/svg+xml")


@app.get("/health")
def health():
    return jsonify(ok=True)


@app.get("/api/load")
def load():
    key_ready = bool(_read_api_key())
    payload = {
        "default_station": _read_state_selection(),
        "presets": PRESET_STATIONS,
        "oa12601_enabled": key_ready,
        "all_lines": _all_lines_payload(),
    }
    if not key_ready:
        payload["setup_required"] = True
        payload["notice"] = (
            "SEOUL_API_KEY 환경변수가 설정되지 않았습니다. "
            "서울 열린데이터광장 OA-12601 인증키를 호스팅 환경변수에 등록하면 실시간 열차 정보가 표시됩니다."
        )
    return jsonify(payload)


@app.get("/api/metro-map")
def metro_map():
    svg_path = os.path.join(STATIC_DIR, "seoul-metro-map.svg")
    if not os.path.exists(svg_path):
        return ("", 404)
    with open(svg_path, "r", encoding="utf-8") as f:
        return (f.read(), 200, {"Content-Type": "image/svg+xml; charset=utf-8"})


@app.get("/api/arrivals")
def arrivals():
    station = request.args.get("station") or "안양역"
    force = request.args.get("force") == "1"
    return jsonify(_fetch_arrivals(station, force=force))


if __name__ == "__main__":
    app.run(host="0.0.0.0", port=_port(), debug=False)
