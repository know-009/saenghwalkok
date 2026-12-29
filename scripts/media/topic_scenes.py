#!/usr/bin/env python3
"""생활콕 이미지 주제 장면 사전 — 글 제목·설명의 핵심 주제를 구체 사물·장면(영문)으로 직접 변환한다.

2026-12-27 개편 배경:
  이미지 기획이 고정 예시(저금통·동전·머그컵 등)로 흘러 연말정산·고향사랑기부제·한파 글의
  사진이 모두 비슷한 소품으로 반복됐다. 이제는 글 제목의 핵심 주제어를 먼저 찾아
  슬롯(대표 cover · 본문 photo-1 · photo-2)별로 **서로 다른** 구체 사물·장소·구도와
  스톡 검색어를 돌려준다.

규칙:
  * topics[].keys — 제목·설명에서 찾을 한국어/영문 주제어(가중치). 제목에 있으면 3배 가중.
  * scenes — (한국어 장면 라벨, 영문 장면 설명) 3개 이상. 같은 주제라도 슬롯마다 다른 장면을 쓴다.
  * stock — 장면별 무료 스톡(CC0/PD) 검색어. 장면과 같은 순서.
  * 최근 글에서 이미 쓴 같은 주제(avoid_topics)는 장면을 한 칸씩 돌려 연속 반복을 피한다.
"""
from __future__ import annotations

TOPIC_VERSION = 2  # 기획 결과에 기록 — 버전이 다르면 이전 기획을 재사용하지 않는다


def _t(tid: str, keys: dict[str, int], scenes: list[tuple[str, str]], stock: list[str]) -> dict:
    return {
        "id": tid,
        "keys": keys,
        "scenes": [{"label": ko, "prompt": en} for ko, en in scenes],
        "stock": list(stock),
    }


# 주제 사전 — 더 구체적인 주제(연말정산)를 앞에 두고, 일반 주제(세금)를 뒤에 둔다.
TOPICS: list[dict] = [
    _t(
        "yearend-tax",
        {"연말정산": 3, "연금저축": 2, "IRP": 2, "월세 세액공제": 3, "세액공제": 1,
         "신용카드 소득공제": 2, "부양가족 공제": 2, "공제신고서": 2, "의료비 공제": 2},
        [
            ("영수증 더미와 세금 체크리스트",
             "a neat stack of blank white paper receipts, a pen, and a small blank checklist notepad "
             "beside a closed silver laptop on a wooden desk, soft daylight"),
            ("세금 서류철과 계산기",
             "a row of upright paper document folders in muted colors, a calculator, and a pen "
             "on a clean office desk, soft window light"),
            ("봉투에 담긴 영수증과 커피",
             "an open plain manila envelope with tidy blank paper slips spilling onto a wooden table, "
             "a warm cup of coffee beside it, morning light"),
        ],
        ["tax receipts documents desk", "document folders calculator", "envelope papers wooden table"],
    ),
    _t(
        "monthly-rent-credit",
        {"월세 세액공제": 4, "월세액 세액공제": 4, "월세 공제": 4, "월세": 2, "전입신고": 2,
         "경정청구": 2, "임대차": 2},
        [
            ("원룸 창가와 침대",
             "a small empty studio apartment room with a bed, a bright window and a wooden desk, "
             "interior photography, natural daylight"),
            ("열쇠와 임대차계약서",
             "close-up of a brass house key resting on a blank paper lease contract on a wooden desk, "
             "soft daylight, photography"),
            ("집 열쇠와 집 모형",
             "a house key and a small ceramic house model on a wooden table, soft daylight, photography"),
        ],
        ["studio apartment window bed", "house key lease contract", "house key ceramic house model"],
    ),
    _t(
        "pension-irp",
        {"연금저축": 3, "IRP": 3, "연금계좌": 4, "연금통장": 4, "퇴직연금": 2, "중도해지": 3},
        [
            ("돼지 저금통과 동전",
             "a pink piggy bank and a stack of coins on a wooden table, soft daylight, photography"),
            ("유리병에 담긴 동전",
             "a glass jar full of coins on a wooden desk, close-up, warm daylight, photography"),
            ("계산기와 동전",
             "a calculator beside a stack of coins and a pen on a wooden desk, soft daylight, photography"),
        ],
        ["piggy bank coins", "glass jar coins", "calculator coins desk"],
    ),
    _t(
        "card-spending",
        {"신용카드": 4, "체크카드": 4, "현금영수증": 4, "카드 소득공제": 4, "황금비율": 3,
         "전통시장": 2, "대중교통": 2},
        [
            ("지갑 속 신용카드",
             "a credit card sticking out of a brown leather wallet on a wooden table, close-up, "
             "soft daylight, photography"),
            ("카드 결제 단말기",
             "a card payment terminal on a store counter, close-up, soft daylight, photography"),
            ("신용카드와 선물 상자",
             "a credit card and a gift box on a wooden table, soft daylight, photography"),
        ],
        ["credit card wallet table", "card payment terminal counter", "credit card gift box"],
    ),
    _t(
        "dependents",
        {"부양가족": 4, "인적공제": 4, "기본공제": 4, "부모님": 4, "형제자매": 2, "맞벌이": 2},
        [
            ("공원 벤치의 노부부",
             "an elderly couple sitting on a park bench in autumn, seen from behind, warm light, photography"),
            ("공원을 걷는 가족",
             "a multigenerational family walking together on a park path, seen from behind, "
             "warm afternoon light, photography"),
            ("손잡고 걷는 세 가족",
             "a family of three holding hands walking in a park, seen from behind, warm light, photography"),
        ],
        ["elderly couple park bench", "family walking park path", "family holding hands park"],
    ),
    _t(
        "tax-generic",
        {"종합소득세": 3, "부가가치세": 3, "부가세": 3, "재산세": 3, "자동차세": 3, "소득세": 2,
         "세금": 2, "국세청": 1, "환급": 1, "연금소득세": 2, "상속세": 3, "증여세": 3},
        [
            ("세금 서류와 계산기",
             "a stack of blank official paper forms and a pen on a wooden desk beside a calculator, "
             "soft morning light"),
            ("서류철을 정리한 책상",
             "a tidy home office desk with paper folders in a pen holder, a desk lamp and a small plant, "
             "natural daylight"),
            ("안경과 영수증 뭉치",
             "a pair of reading glasses resting on a stack of blank paper slips on a wooden desk, "
             "warm daylight"),
        ],
        ["tax forms calculator pen", "office desk paper folders", "paperwork envelope table"],
    ),
    _t(
        "hometown-donation",
        {"고향사랑기부제": 3, "고향사랑기부": 3, "고향사랑e음": 3, "고향사랑": 3, "답례품": 3, "기부금": 1},
        [
            ("지역 농산물 선물 바구니",
             "a woven basket filled with fresh local farm produce, red apples, a small sack of rice, "
             "and a jar of golden honey, on a wooden market table, warm daylight"),
            ("한국 시골 마을 풍경",
             "a small Korean countryside village with tiled roofs, green fields and low hills "
             "under soft morning sunlight, wide landscape"),
            ("지역 특산품 선물 상자",
             "a wrapped gift box of local specialties beside a jar of honey and a small sack of rice "
             "on a rustic wooden table, warm light"),
        ],
        ["local farm produce basket", "korean countryside village fields", "gift box local specialties"],
    ),
    _t(
        "cold-wave",
        {"한파주의보": 3, "한파경보": 3, "한파": 3, "폭설": 3, "대설": 2, "강추위": 3, "동파": 3,
         "제설": 2, "결빙": 2},
        [
            ("눈 내리는 겨울 거리와 실외 온도계",
             "a frosty outdoor wall thermometer hanging on a wooden post beside a snowy winter street "
             "with bare trees, small snowflakes falling, pale blue morning light"),
            ("눈 쌓인 주택가 골목",
             "a snow-covered residential alley with thick snow piled on rooftops and parked cars, "
             "cold blue dusk light, quiet winter scene"),
            ("수도관 보온재와 얼어붙은 마당",
             "outdoor water pipes wrapped in white insulation foam with a dripping brass faucet "
             "in a snowy backyard, winter morning light"),
        ],
        ["snowy winter street", "snow covered roofs alley", "frozen pipe insulation"],
    ),
    _t(
        "heating-energy",
        {"난방비": 3, "에너지바우처": 3, "도시가스": 2, "난방": 2, "전기요금": 2, "가스비": 3,
         "보일러": 2, "에너지": 1, "전기세": 3, "절전": 2},
        [
            ("창가 라디에이터",
             "a white radiator heater under a window in a warm Korean apartment living room, "
             "soft winter daylight"),
            ("보일러와 가스 계량기",
             "a home boiler unit with tidy copper pipes and a gas meter mounted on a utility room wall, "
             "natural light"),
            ("스탠드 조명과 멀티탭",
             "a small warm bedside lamp and a power strip on a wooden desk in a cozy room, evening light"),
        ],
        ["radiator under window", "home boiler pipes", "gas meter wall"],
    ),
    _t(
        "savings-rates",
        {"정기예금": 3, "예적금": 3, "정기적금": 3, "적금": 3, "예금": 3, "금리": 2, "이자": 1,
         "저축은행": 2, "우대금리": 2},
        [
            ("동전 더미와 은행 건물 모형",
             "tall stacks of coins in front of a small classic bank building model on a wooden desk, "
             "soft daylight"),
            ("은행 창구와 동전 항아리",
             "a clean modern bank counter interior with warm wood panels and a glass jar of coins, "
             "no signs, natural light"),
            ("유리병에 모은 동전과 계산기",
             "a clear glass jar filled with coins beside a calculator and a small green plant "
             "on a wooden desk, morning light"),
        ],
        ["stacked coins bank", "bank counter interior", "glass jar coins"],
    ),
    _t(
        "minimum-wage",
        {"최저임금": 3, "주휴수당": 3, "실수령액": 3, "연봉": 2, "월급": 2, "시급": 2, "급여": 1},
        [
            ("출근 기록계와 작업장 입구",
             "a wall-mounted time clock punch machine in a clean factory entrance beside a blank wall board, "
             "morning light"),
            ("자동차 조립 라인",
             "a modern car assembly line with robotic arms and a partly built car body in a bright clean "
             "factory, cool industrial light"),
            ("계산기와 봉투가 놓인 책상",
             "a calculator and a plain blank pay envelope on a wooden desk beside a cup of coffee, "
             "soft daylight"),
        ],
        ["time clock factory", "car assembly line factory", "calculator desk envelope"],
    ),
    _t(
        "birth-childcare",
        {"출산": 3, "육아": 3, "부모급여": 3, "아동수당": 3, "신생아": 3, "임신": 2, "어린이집": 2},
        [
            ("아기 양말과 담요",
             "a pair of tiny knitted baby booties and a soft folded blanket on a white bed, "
             "soft morning daylight"),
            ("유아 장난감 블록",
             "wooden toy blocks and a soft knitted blanket on a bright nursery floor, warm daylight"),
            ("공원 산책로의 유모차",
             "a modern baby stroller parked on a sunny park path with green trees, soft daylight"),
        ],
        ["baby booties blanket", "wooden toy blocks", "baby stroller park"],
    ),
    _t(
        "support-subsidy",
        {"지원금": 2, "보조금": 2, "수당": 2, "청년": 2, "월세 지원": 2, "정부24": 2, "복지": 1,
         "신청": 1, "지원": 1, "공공서비스": 2},
        [
            ("집 모형과 신청 서류",
             "a small ceramic house model next to a plain folder of blank documents and a pen "
             "on a clean wooden desk, soft daylight"),
            ("주민센터 창구",
             "a bright public service center counter with a wooden bench and a potted plant, "
             "no signs or screens, daylight"),
            ("집 열쇠와 계약 서류",
             "hands holding a set of house keys over a wooden table beside a plain document folder, "
             "soft natural light"),
        ],
        ["house keys documents desk", "public service center counter", "house model folder desk"],
    ),
    _t(
        "housing-rent",
        {"월세": 2, "전세": 2, "임대": 2, "청약": 2, "아파트": 2, "부동산": 2, "주택": 1},
        [
            ("한국 아파트 단지",
             "a row of Korean apartment buildings in warm afternoon light, seen from a quiet neighborhood street"),
            ("집 열쇠와 계약서 서류철",
             "a set of house keys resting on a plain lease contract folder on a wooden table, soft daylight"),
            ("작은 원룸 창가",
             "a cozy small studio apartment room with a sunlit window and a potted plant, warm daylight"),
        ],
        ["korean apartment buildings", "house keys contract", "small apartment interior"],
    ),
    _t(
        "ipo-stock",
        {"공모주": 3, "IPO": 3, "상장": 2, "청약 일정": 2, "주식": 1, "배당": 1, "증권": 1, "시황": 1},
        [
            ("상승 막대 모형과 동전",
             "a small wooden rising bar chart model beside stacks of coins on an office desk, "
             "soft morning light"),
            ("금융가 빌딩 숲",
             "a modern financial district skyline with glass office towers at sunrise, soft golden light"),
            ("노트와 안경이 놓인 책상",
             "a closed notebook, reading glasses and a calculator on a clean wooden desk by a window, "
             "morning light"),
        ],
        ["financial district skyline", "bar chart coins", "office desk glasses calculator"],
    ),
    _t(
        "disclosure-dart",
        {"DART": 3, "공시": 3, "주요사항보고": 2, "발행공시": 2, "사업보고서": 2},
        [
            ("유리벽 기업 사옥",
             "a modern corporate office building with glass walls under a clear sky, low angle, soft daylight"),
            ("회의실 서류철 더미",
             "stacks of plain paper document folders on a conference table in a bright meeting room, "
             "natural light"),
            ("노트북과 커피가 놓인 사무실 책상",
             "a closed laptop and a cup of coffee on a tidy wooden office desk beside a small plant, "
             "morning light"),
        ],
        ["corporate office building glass", "documents folders meeting table", "laptop coffee office desk"],
    ),
    _t(
        "fortune",
        {"운세": 2, "사주": 2, "꿈해몽": 3, "꿈": 1, "일진": 2, "삼재": 2, "띠별": 2, "만세력": 2,
         "별자리": 2, "택일": 2, "대보름": 1},
        [
            ("한옥 기와 위의 보름달",
             "a full moon rising over a traditional Korean hanok tiled roof, calm night sky, deep blue tones"),
            ("안개 낀 강마을 해돋이",
             "a serene Korean river valley at sunrise with soft mist and golden light, wide landscape"),
            ("창가의 매화 가지",
             "a blooming plum branch in a small ceramic vase on a wooden table by a sunlit window, "
             "gentle morning light"),
        ],
        ["full moon hanok roof", "sunrise mist river korea", "plum blossom vase"],
    ),
    _t(
        "calendar-holiday",
        {"캘린더": 3, "공휴일": 3, "대체공휴일": 3, "설날": 3, "추석": 3, "연휴": 2, "달력": 2,
         "명절": 2, "연차": 1},
        [
            ("빈 탁상 달력과 화분",
             "a blank flip desk calendar, a pen and a small green plant on a wooden desk "
             "in soft morning light"),
            ("설 연휴 한옥 대문",
             "a traditional Korean hanok gate with wooden doors and warm lantern light at dusk, "
             "gentle snow falling"),
            ("명절 음식 상차림",
             "a wooden table with a bowl of rice cake soup and small traditional Korean side dishes, "
             "warm daylight"),
        ],
        ["desk calendar pen plant", "korean hanok gate", "korean traditional food table"],
    ),
    _t(
        "unemployment-benefit",
        {"실업급여": 4, "구직급여": 4, "정년퇴직": 3, "고용센터": 3, "소정급여일수": 3,
         "이직확인서": 3, "고용보험": 2},
        [
            ("고용센터 창구와 서류",
             "a bright public employment service office counter with wooden desks and a computer, "
             "softly blurred people in the background, no signs, natural daylight, photography"),
            ("구직신청서를 작성하는 책상",
             "close-up of hands holding a pen filling out a blank paper form on a wooden desk "
             "beside an open laptop and a cup of coffee, soft morning light, photography"),
            ("노트북으로 구직 활동을 하는 중년",
             "a middle-aged person sitting at a kitchen table using a laptop beside a blank notebook, "
             "seen from the side, warm window daylight, no text, photography"),
        ],
        ["employment office counter", "application form pen desk", "laptop notebook home table"],
    ),
    _t(
        "retirement-pay-tax",
        {"퇴직소득세": 4, "퇴직연금": 4, "일시금": 4, "퇴직금": 4, "근속연수": 4,
         "연금 수령": 3, "연금수령": 3},
        [
            ("퇴직금 계산서와 안경",
             "a calculator, a pen and a neat stack of blank white paper documents beside reading glasses "
             "on a wooden desk, soft afternoon light, photography"),
            ("연금 계획 달력과 화분",
             "a blank monthly desk calendar, a pencil and a small potted plant on a wooden desk "
             "by a sunlit window, calm retirement planning scene, photography"),
            ("가계부와 동전 항아리",
             "a clean glass jar with coins next to a blank notebook and a cup of tea "
             "on a wooden kitchen table, warm daylight, photography"),
        ],
        ["calculator documents reading glasses", "desk calendar pencil plant", "glass jar coins notebook"],
    ),
    _t(
        "health-insurance-retirement",
        {"피부양자": 4, "임의계속가입": 4, "지역가입자": 4, "건강보험": 4, "건보료": 3, "장기요양": 2},
        [
            ("보험료 고지서와 계산기",
             "a plain paper bill envelope, a calculator and a pen on a wooden desk, "
             "soft daylight, no text legible, photography"),
            ("병원 대기실 의자와 화분",
             "a bright clinic waiting area with wooden chairs and a potted plant, no signs, natural daylight"),
            ("공원을 걷는 노부부",
             "an elderly Korean couple walking hand in hand on a park path in autumn, seen from behind, "
             "warm light, photography"),
        ],
        ["bill envelope calculator desk", "clinic waiting room chairs", "senior couple park autumn"],
    ),
    _t(
        "insurance-pension",
        {"건강보험": 3, "실손보험": 3, "실손": 3, "국민연금": 3, "보험료": 2, "연금": 2,
         "퇴직금": 2, "실업급여": 3, "산재": 3, "상급종합병원": 1},
        [
            ("청진기와 서류철",
             "a stethoscope resting on a plain paper folder on a clean wooden desk, soft daylight"),
            ("병원 대기실",
             "a bright clinic waiting area with wooden chairs and a potted plant, no signs, natural daylight"),
            ("공원을 걷는 노부부",
             "an elderly Korean couple walking hand in hand on a park path in autumn, seen from behind, warm light"),
        ],
        ["stethoscope documents desk", "clinic waiting room chairs", "senior couple park autumn"],
    ),
    _t(
        "weather-season",
        {"폭염": 3, "태풍": 3, "장마": 3, "미세먼지": 3, "황사": 3, "무더위": 2, "꽃가루": 2,
         "날씨": 1},
        [
            ("비 오는 거리와 우산",
             "a hand holding a clear umbrella on a rainy city street with wet pavement reflections, "
             "soft grey daylight"),
            ("더운 날 창가 선풍기",
             "an electric fan and a glass of iced lemonade on a wooden table by a bright sunlit window, "
             "summer heat"),
            ("장마철 창문 빗방울",
             "raindrops on a window glass with blurred green street outside, soft grey afternoon light"),
        ],
        ["umbrella rainy street", "electric fan summer window", "rain drops window"],
    ),
    _t(
        "policy-issue",
        {"보건복지부": 3, "복지부": 2, "정책": 2, "정부": 2, "대책": 2, "브리핑": 2, "발표": 1,
         "이슈": 2, "개편": 2, "제도": 1, "법안": 2},
        [
            ("정부청사 건물",
             "a grand Korean government office building with stone columns and a white flag, "
             "clear morning sky"),
            ("브리핑룸 마이크",
             "a row of microphones on a press briefing podium in an empty briefing room, soft light"),
            ("신문과 안경이 놓인 책상",
             "a folded blank newspaper, reading glasses and a cup of coffee on a wooden desk "
             "by a sunlit window"),
        ],
        ["government building columns korea", "press briefing microphones", "desk reading glasses coffee"],
    ),
    _t(
        "vehicle-car",
        {"자동차세": 3, "자동차보험": 3, "자동차": 2, "차량": 2, "정비": 2, "타이어": 2},
        [
            ("정비소 엔진룸",
             "a clean modern car engine bay in an auto repair workshop, soft industrial lighting"),
            ("타이어를 정비하는 손",
             "a mechanic's gloved hands working on a car wheel in a bright auto repair garage, daylight"),
            ("자동차 열쇠와 서류",
             "a car key fob and a plain document on a wooden desk beside a small house model, soft daylight"),
        ],
        ["car engine repair workshop", "mechanic wheel garage", "car key documents desk"],
    ),
]


def _norm(text: str) -> str:
    return str(text or "").lower()


def _match_score(topic: dict, title_low: str, body_low: str) -> tuple[int, int]:
    """(가중 점수, 일치한 가장 긴 키 길이). 제목 일치는 3배."""
    best = 0
    longest = 0
    for key, weight in topic["keys"].items():
        k = key.lower()
        if k in title_low:
            if weight * 3 > best or (weight * 3 == best and len(k) > longest):
                best = weight * 3
                longest = len(k)
            elif weight * 3 == best:
                longest = max(longest, len(k))
        elif k in body_low:
            if weight > best:
                best = weight
                longest = len(k)
    return best, longest


def match_topic(title: str, description: str = "", summary: list | None = None,
                h2s: list | None = None) -> dict | None:
    """글 제목·설명·요약에서 핵심 주제를 찾는다. 못 찾으면 None."""
    title_low = _norm(title)
    body_low = " ".join([_norm(description), _norm(" ".join(str(s) for s in (summary or []))),
                         _norm(" ".join(str(h) for h in (h2s or [])))])
    best_topic = None
    best_key = (0, 0)
    for topic in TOPICS:
        score, longest = _match_score(topic, title_low, body_low)
        if score <= 0:
            continue
        key = (score, longest)
        if key > best_key:
            best_key = key
            best_topic = topic
    return best_topic


def topic_plan(title: str, description: str, summary: list | None, n_photos: int,
               slots: list[dict] | None = None, avoid_topics: list | None = None) -> dict | None:
    """주제가 사전에 있으면 슬롯별(대표 1 + 본문 n) 장면·스톡 검색어를 돌려준다. 없으면 None.

    slots: [{"role": "cover"|"photo", "style": ...}, ...] — 화풍은 그대로 받아 쓴다.
    avoid_topics: 최근 글에서 쓴 주제 id 목록 — 같은 주제가 겹치면 장면을 한 칸씩 돌린다.
    """
    topic = match_topic(title, description, summary)
    if not topic:
        return None
    scenes = topic["scenes"]
    stock = topic["stock"]
    ns = len(scenes)
    offset = 0
    if avoid_topics:
        offset = sum(1 for t in avoid_topics if t == topic["id"]) % ns
    slots = list(slots or [])
    cover_style = (slots[0].get("style") if slots else "") or ""
    photo_styles = [s.get("style") for s in slots[1:1 + n_photos]]
    while len(photo_styles) < n_photos:
        photo_styles.append("")

    def item(idx: int, style: str, role: str) -> dict:
        scene = scenes[(offset + idx) % ns]
        q = stock[(offset + idx) % len(stock)] if stock else ""
        caption = f"{scene['label']} 장면을 담았습니다."
        alt = scene["label"] if role == "cover" else f"{scene['label']} 장면"
        out = {
            "prompt": scene["prompt"], "alt": alt, "caption": caption, "stock_query": q,
            "style": style, "topic": topic["id"], "scene": (offset + idx) % ns,
        }
        if slots and idx < len(slots) and slots[idx].get("composition") is not None:
            out["composition"] = slots[idx]["composition"]
        return out

    return {
        "cover": item(0, cover_style, "cover"),
        "photos": [item(i + 1, photo_styles[i] or "", "photo") for i in range(n_photos)],
        "model": "topic-scenes",
        "planned_at": None,
        "topic": topic["id"],
        "topic_version": TOPIC_VERSION,
        "slots": slots,
    }


def scene_labels(topic_id: str) -> list[str] | None:
    """테스트·문서용: 주제 id의 한국어 장면 라벨 목록."""
    for topic in TOPICS:
        if topic["id"] == topic_id:
            return [s["label"] for s in topic["scenes"]]
    return None
