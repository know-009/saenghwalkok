#!/usr/bin/env python3
"""생활콕 M2 무료 도구 페이지 정의(운세·사주·꿈해몽·예적금 계산기).

- 모든 계산은 브라우저에서만 수행(서버 전송·저장 없음).
- templates/tool.html + DESIGN_SYSTEM.md의 .tool-panel 규격을 사용한다.
- 데이터: data/saju_table.json(lunar-python 1.5.0으로 생성) → /data/saju_table.json,
        data/dream_keywords.json은 꿈해몽 페이지에 인라인 임베드.
"""
from __future__ import annotations

import html
import json
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]

TODAY = "2026-12-24"  # 빌드 기준일(테스트 결정성). 계산기 기본값은 브라우저 JS가 오늘(KST)로 채운다.

FORTUNE_TOOL_CARDS = [
    {"href": "/fortune/daily/", "title": "오늘의 운세·띠별 일진", "desc": "날짜를 고르면 그날의 일진(60갑자)과 12띠별 흐름을 바로 보여 줍니다.", "badge": "무료 도구"},
    {"href": "/fortune/saju/", "title": "간편 사주·만세력·삼재", "desc": "양력·음력 생년월일시로 사주 네 기둥과 띠, 삼재를 계산합니다. 1900~2050년.", "badge": "무료 도구"},
    {"href": "/fortune/dream/", "title": "꿈해몽 검색기", "desc": "보편 상징 24종을 카테고리·키워드로 실시간 검색합니다.", "badge": "무료 도구"},
]


def _esc(s: str) -> str:
    return html.escape(str(s), quote=True)


def _json_script(obj) -> str:
    return json.dumps(obj, ensure_ascii=False, separators=(",", ":")).replace("</", "<\\/")


# 공통 JS: 날짜·60갑자 유틸 (daily/saju 페이지 각각에 인라인 삽입)
_COMMON_JS = r"""
const STEMS = '甲乙丙丁戊己庚辛壬癸';
const BRANCHES = '子丑寅卯辰巳午未申酉戌亥';
const ZODIAC_ORDER = ['쥐','소','호랑이','토끼','용','뱀','말','양','원숭이','닭','개','돼지'];
const BRANCH_HANJA = ['子','丑','寅','卯','辰','巳','午','未','申','酉','戌','亥'];
function jdn(y, m, d) {
  const a = Math.floor((14 - m) / 12);
  const y2 = y + 4800 - a;
  const m2 = m + 12 * a - 3;
  return d + Math.floor((153 * m2 + 2) / 5) + 365 * y2 + Math.floor(y2 / 4) - Math.floor(y2 / 100) + Math.floor(y2 / 400) - 32045;
}
function todayKst() {
  return new Date(Date.now() + 9 * 3600 * 1000).toISOString().slice(0, 10);
}
async function loadTable() {
  const res = await fetch('/data/saju_table.json');
  if (!res.ok) throw new Error('HTTP ' + res.status);
  const t = await res.json();
  const bin = atob(t.data);
  const bytes = new Uint8Array(bin.length);
  for (let i = 0; i < bin.length; i++) bytes[i] = bin.charCodeAt(i);
  t.bytes = bytes;
  t.startMs = Date.UTC(Number(t.start.slice(0, 4)), Number(t.start.slice(5, 7)) - 1, Number(t.start.slice(8, 10)));
  t.dayMs = 86400000;
  t.trMap = {};
  (t.transitions || []).forEach(function (x) { t.trMap[x.i] = x; });
  return t;
}
function dayIndexFromYmd(t, y, m, d) {
  return Math.round((Date.UTC(y, m - 1, d) - t.startMs) / t.dayMs);
}
function ymdFromIndex(t, i) {
  const dt = new Date(t.startMs + i * t.dayMs);
  return [dt.getUTCFullYear(), dt.getUTCMonth() + 1, dt.getUTCDate()];
}
function lunarYearOf(sy, sm, lm) {
  return (sm === 1 || (sm === 2 && lm >= 11)) ? sy - 1 : sy;
}
function setFieldError(id, on, msg) {
  const input = document.getElementById(id);
  const err = document.getElementById(id + '-error');
  const field = input ? input.closest('.field') : null;
  if (input) input.setAttribute('aria-invalid', on ? 'true' : 'false');
  if (field) field.classList.toggle('is-invalid', !!on);
  if (err) {
    err.hidden = !on;
    if (on && msg) err.textContent = msg;
  }
  return !on;
}
function setSummary(value, sub) {
  const v = document.getElementById('tool-summary-value');
  const s = document.getElementById('tool-summary-sub');
  if (v && value != null) v.textContent = value;
  if (s && sub != null) s.textContent = sub;
}
"""


# ---------------------------------------------------------------------------
# 1) 오늘의 운세 / 띠별·일진 운세
# ---------------------------------------------------------------------------
_DAILY_JS = _COMMON_JS + r"""
const INTERP = __INTERP__;
const SAMHAP = [[8,0,4],[5,9,1],[2,6,10],[11,3,7]];
const YUKHAP = [[0,1],[2,11],[3,10],[4,9],[5,8],[6,7]];
const HYEONG = [[2,5],[5,8],[8,2],[1,10],[10,7],[7,1],[0,3],[3,0],[4,4],[6,6],[9,9],[11,11]];
const PA = [[0,9],[9,0],[3,6],[6,3],[4,1],[1,4],[7,10],[10,7],[2,11],[11,2],[5,8],[8,5]];
const HAE = [[0,7],[7,0],[1,6],[6,1],[2,5],[5,2],[3,4],[4,3],[8,11],[11,8],[9,10],[10,9]];
function hasPair(list, a, b) {
  for (let i = 0; i < list.length; i++) {
    if ((list[i][0] === a && list[i][1] === b) || (list[i][0] === b && list[i][1] === a)) return true;
  }
  return false;
}
function relationOf(z, dbr) {
  if (z === dbr) return { label: '같은 띠', score: 1 };
  if ((z + 6) % 12 === dbr) return { label: '충(沖)', score: -2 };
  for (let i = 0; i < SAMHAP.length; i++) {
    if (SAMHAP[i].indexOf(z) >= 0 && SAMHAP[i].indexOf(dbr) >= 0) return { label: '삼합(三合)', score: 2 };
  }
  if (hasPair(YUKHAP, z, dbr)) return { label: '육합(六合)', score: 2 };
  if (hasPair(HYEONG, z, dbr)) return { label: '형(刑)', score: -1 };
  if (hasPair(PA, z, dbr)) return { label: '파(破)', score: -1 };
  if (hasPair(HAE, z, dbr)) return { label: '해(害)', score: -1 };
  return { label: '무난', score: 0 };
}
let TABLE = null;
const dateInput = document.getElementById('date');
const resultCard = document.getElementById('tool-result');
const resultValue = document.getElementById('tool-result-value');
const resultSub = document.getElementById('tool-result-sub');
const rowsBox = document.getElementById('daily-rows');
function setToday() {
  dateInput.value = todayKst();
  dateInput.max = TABLE ? TABLE.end : '2050-12-31';
  dateInput.min = TABLE ? TABLE.start : '1900-01-01';
}
function ganjiRelationKey(se, be) {
  if (se === be) return '결집';
  if (INTERP.generates[se] === be) return '발산';
  if (INTERP.generates[be] === se) return '받침';
  if (INTERP.controls[se] === be) return '주도';
  return '제어';
}
function elemLabel(e) { return e + '(' + INTERP.elements[e].hanja + ')'; }
function renderDailyGanji(dayGz) {
  const box = document.getElementById('daily-ganji');
  if (!box) return;
  const stem = dayGz[0], branch = dayGz[1];
  const sInfo = INTERP.stems[stem], bInfo = INTERP.branches[branch];
  const se = sInfo.element, be = bInfo.element;
  const rel = INTERP.ganji_relations[ganjiRelationKey(se, be)];
  const acts = INTERP.day_stem_actions[se];
  const em = INTERP.elements[se], bm = INTERP.elements[be];
  box.innerHTML = ''
    + '<div class="detail-block ganji-card">'
    + '<h3 class="detail-title">오늘의 일진 한눈에 — ' + dayGz + '일</h3>'
    + '<div class="keyword-list">'
    + sInfo.keywords.map(function (k) { return '<span class="keyword-chip">' + k + '</span>'; }).join('')
    + bInfo.keywords.map(function (k) { return '<span class="keyword-chip">' + k + '</span>'; }).join('')
    + '</div>'
    + '<dl class="detail-list">'
    + '<div><dt>천간 ' + stem + '</dt><dd>' + sInfo.title + ' · ' + elemLabel(se) + ' ' + sInfo.polarity + '. ' + sInfo.summary + '</dd></div>'
    + '<div><dt>지지 ' + branch + '</dt><dd>' + bInfo.hours + '의 기운 · ' + elemLabel(be) + '. ' + bInfo.summary + '</dd></div>'
    + '</dl>'
    + '<div class="callout callout--tip"><span class="callout-title">오늘의 분위기 · ' + rel.label + '</span><p>' + rel.mood + '</p></div>'
    + '<dl class="detail-list">'
    + '<div><dt>추천 행동</dt><dd>' + rel.do + ' ' + acts.do + '</dd></div>'
    + '<div><dt>조심할 점</dt><dd>' + rel.avoid + ' ' + acts.avoid + '</dd></div>'
    + '<div><dt>행운 요소</dt><dd>천간 ' + elemLabel(se) + ' 기준으로 색 ' + em.color + ', 숫자 ' + em.numbers + ', 방향 ' + em.direction + '을 참고해 보세요. 보조로 지지 ' + elemLabel(be) + '의 색 ' + bm.color + ', 숫자 ' + bm.numbers + ', 방향 ' + bm.direction + '도 함께 보면 좋습니다.</dd></div>'
    + '</dl>'
    + '</div>';
}
function renderZodiacCards(dayBranch) {
  rowsBox.textContent = '';
  const head = document.createElement('div');
  head.className = 'daily-cards-head';
  head.textContent = '12띠별 오늘의 운세 — 총운 · 일/학업 · 재물 · 대인';
  rowsBox.appendChild(head);
  for (let z = 0; z < 12; z++) {
    const rel = relationOf(z, dayBranch);
    const lv = INTERP.daily_levels[String(rel.score)];
    const phrase = INTERP.relations[rel.label] || INTERP.relations['무난'];
    const card = document.createElement('div');
    card.className = 'result-row zodiac-card';
    card.innerHTML = ''
      + '<div class="zodiac-head"><span class="zodiac-name">' + ZODIAC_ORDER[z] + '띠 (' + BRANCH_HANJA[z] + ')</span>'
      + '<span class="zodiac-badges"><span class="badge">' + rel.label + '</span><span class="badge ' + lv.badge + '">' + lv.label + '</span></span></div>'
      + '<p class="zodiac-total"><strong>총운</strong>' + phrase + ' ' + lv.total + '</p>'
      + '<dl class="zodiac-grid">'
      + '<div><dt>일·학업</dt><dd>' + lv.study + '</dd></div>'
      + '<div><dt>재물</dt><dd>' + lv.money + '</dd></div>'
      + '<div><dt>대인</dt><dd>' + lv.people + '</dd></div>'
      + '</dl>';
    rowsBox.appendChild(card);
  }
}
function runDaily(show) {
  const v = (dateInput.value || '').trim();
  const m = /^(\d{4})-(\d{2})-(\d{2})$/.exec(v);
  if (!m) return setFieldError('date', true, '날짜를 YYYY-MM-DD 형식으로 입력해 주세요.');
  const y = Number(m[1]), mo = Number(m[2]), da = Number(m[3]);
  if (y < 1900 || y > 2050) return setFieldError('date', true, '1900-01-01~2050-12-31 범위의 날짜만 볼 수 있습니다.');
  const dt = new Date(Date.UTC(y, mo - 1, da));
  if (dt.getUTCFullYear() !== y || dt.getUTCMonth() !== mo - 1 || dt.getUTCDate() !== da) return setFieldError('date', true, '존재하지 않는 날짜입니다.');
  const idx = dayIndexFromYmd(TABLE, y, mo, da);
  if (idx < 0 || idx >= TABLE.days) return setFieldError('date', true, '1900-01-01~2050-12-31 범위의 날짜만 볼 수 있습니다.');
  setFieldError('date', false);
  const b = idx * 4;
  const leap = !!(TABLE.bytes[b] & 0x80);
  const lm = TABLE.bytes[b] & 0x7f;
  const ld = TABLE.bytes[b + 1];
  const lunarYear = lunarYearOf(y, mo, lm);
  const dayIdx = ((jdn(y, mo, da) + 49) % 60 + 60) % 60;
  const dayGz = TABLE.ganzhi[dayIdx];
  const dayBranch = dayIdx % 12;
  const yearGz = TABLE.ganzhi[((lunarYear - 1984) % 60 + 60) % 60];
  const yearZodiac = ZODIAC_ORDER[((lunarYear - 4) % 12 + 12) % 12];
  resultValue.textContent = dayGz + '일';
  resultSub.textContent = '음력 ' + lunarYear + '-' + String(lm).padStart(2, '0') + '-' + String(ld).padStart(2, '0') + (leap ? ' (윤달)' : '') + ' · ' + yearGz + '년(' + yearZodiac + '띠) · ' + y + '.' + String(mo).padStart(2, '0') + '.' + String(da).padStart(2, '0');
  setSummary(resultValue.textContent, resultSub.textContent);
  renderDailyGanji(dayGz);
  renderZodiacCards(dayBranch);
  if (show) resultCard.hidden = false;
  return true;
}
dateInput.addEventListener('input', function () { setFieldError('date', false); });
document.getElementById('tool-form').addEventListener('submit', function (e) {
  e.preventDefault();
  if (!TABLE) return;
  runDaily(true);
});
document.getElementById('tool-form').addEventListener('reset', function () {
  setTimeout(function () { setToday(); setFieldError('date', false); resultCard.hidden = true; runDaily(false); }, 0);
});
loadTable().then(function (t) {
  TABLE = t;
  setToday();
  runDaily(false);
}).catch(function () {
  const box = document.getElementById('data-load-error');
  if (box) box.hidden = false;
  dateInput.disabled = true;
});
"""

_DAILY_FIELDS = """
    <div class="field">
      <label for="date">운세를 볼 날짜</label>
      <input class="input" id="date" name="date" type="date" autocomplete="off" min="1900-01-01" max="2050-12-31" value="2026-12-24" aria-describedby="date-hint date-error" aria-invalid="false" required>
      <p class="hint" id="date-hint">1900-01-01~2050-12-31 범위. 기본값은 오늘(한국 시간)입니다.</p>
      <p class="error" id="date-error" hidden>1900-01-01~2050-12-31 범위의 날짜를 입력해 주세요.</p>
    </div>
"""

_DAILY_EXTRA = """
<section class="block" aria-labelledby="daily-guide-heading">
  <div class="block-head"><h2 id="daily-guide-heading">오늘의 운세 보는 법</h2></div>
  <p>날짜를 고르면 그날의 <strong>일진(日辰)</strong>과 12띠별 흐름을 보여 줍니다. 일진은 60갑자가 하루마다 돌아가는 기준이고, 띠별 흐름은 그날의 일진 지지와 태어난 해 띠의 관계(삼합·육합·충·형·파·해)를 전통 상징으로 풀어낸 것입니다.</p>
  <ul>
    <li><strong>일진 해설</strong>: 천간·지지의 오행 의미와 오늘의 분위기, 추천 행동·조심할 점, 행운의 색·숫자·방향을 함께 풀어 줍니다.</li>
    <li><strong>띠별 카드</strong>: 12띠마다 총운·일/학업·재물·대인 조언을 카드로 정리합니다.</li>
    <li><strong>일진</strong>: 1900년 1월 1일부터 2050년 12월 31일까지 날짜별 60갑자를 계산해 표시합니다.</li>
    <li><strong>띠 기준</strong>: 음력 설을 기준으로 한 태어난 해의 띠입니다.</li>
    <li><strong>참고용</strong>: 운세는 재미와 참고를 위한 전통 상징 해석이며, 중요한 결정의 근거가 아닙니다.</li>
  </ul>
  <p><a href="/fortune/saju/">간편 사주·만세력 보기</a> · <a href="/fortune/dream/">꿈해몽 검색기</a></p>
</section>
<p class="error" id="data-load-error" hidden>운세 기준 데이터를 불러오지 못했습니다. 잠시 후 새로고침해 주세요.</p>
"""


# ---------------------------------------------------------------------------
# 2) 간편 사주·만세력·삼재
# ---------------------------------------------------------------------------
_SAJU_JS = _COMMON_JS + r"""
const INTERP = __INTERP__;
const SAMHAP = [[8,0,4],[5,9,1],[2,6,10],[11,3,7]];
const SAMJAE_STAGES = ['들삼재', '울삼재', '날삼재'];
const ELEMENTS = ['목(木)','목(木)','화(火)','화(火)','토(土)','토(土)','금(金)','금(金)','수(水)','수(水)'];
let TABLE = null;
const form = document.getElementById('tool-form');
const calSel = document.getElementById('calendar');
const leapField = document.getElementById('leap-field');
const leapBox = document.getElementById('leap');
const hourSel = document.getElementById('hour');
const minuteInput = document.getElementById('minute');
const resultCard = document.getElementById('tool-result');
const resultValue = document.getElementById('tool-result-value');
const resultSub = document.getElementById('tool-result-sub');
const rowsBox = document.getElementById('saju-rows');
const summaryBox = document.getElementById('tool-summary');
const DEFAULT_SUMMARY = summaryBox
  ? { value: document.getElementById('tool-summary-value').textContent, sub: document.getElementById('tool-summary-sub').textContent }
  : null;
function syncCalendar() {
  const lunar = calSel.value === 'lunar';
  leapField.hidden = !lunar;
  if (!lunar) leapBox.checked = false;
  const dayInput = document.getElementById('day');
  dayInput.max = lunar ? '30' : '31';
}
function syncHour() {
  const known = hourSel.value !== '';
  minuteInput.disabled = !known;
  if (!known) minuteInput.value = '0';
}
function intVal(id) {
  const raw = (document.getElementById(id).value || '').trim();
  if (raw === '') return NaN;
  if (!/^-?\d+$/.test(raw)) return NaN;
  return Number(raw);
}
function hourPillarIdx(dayIdx, hour) {
  const hb = Math.floor(((hour + 1) % 24) / 2);
  const stem = (((dayIdx % 10) + (hour === 23 ? 1 : 0)) * 2 + hb) % 10;
  for (let k = stem; k < 60; k += 10) {
    if (k % 12 === hb) return k;
  }
  return 0;
}
function zodiacBranchOfLunarYear(ly) {
  return (((ly - 4) % 12) + 12) % 12;
}
function samjaeInfo(z, ref) {
  let g = null;
  for (let i = 0; i < SAMHAP.length; i++) if (SAMHAP[i].indexOf(z) >= 0) g = SAMHAP[i];
  if (!g) return null;
  const first = g[0];
  const base = 4 + ((first + 9) % 12);
  const k = Math.round((ref - base) / 12);
  const deul = base + 12 * k;
  return { '들삼재': deul, '울삼재': deul + 1, '날삼재': deul + 2 };
}
function findLunarIndex(t, ly, lm, leap, ld) {
  for (let i = 0; i < t.days; i++) {
    const b = i * 4;
    const bm = t.bytes[b] & 0x7f;
    const bl = !!(t.bytes[b] & 0x80);
    if (bm !== lm || bl !== leap || t.bytes[b + 1] !== ld) continue;
    const s = ymdFromIndex(t, i);
    const yl = lunarYearOf(s[0], s[1], bm);
    if (yl === ly) return i;
  }
  return -1;
}
function addRow(label, value) {
  const row = document.createElement('div');
  row.className = 'result-row';
  const l = document.createElement('span'); l.className = 'result-row-label'; l.textContent = label;
  const v = document.createElement('span'); v.className = 'result-row-value'; v.textContent = value;
  row.appendChild(l); row.appendChild(v);
  rowsBox.appendChild(row);
}
function stemElem(ch) { return INTERP.stems[ch].element; }
function branchElem(ch) { return INTERP.branches[ch].element; }
const ELEM_ORDER = ['목','화','토','금','수'];
const ELEM_EN = { '목': 'mok', '화': 'hwa', '토': 'to', '금': 'geum', '수': 'su' };
function elemLabel(e) { return e + '(' + INTERP.elements[e].hanja + ')'; }
function generatingElem(e) {
  let out = '';
  ELEM_ORDER.forEach(function (k) { if (INTERP.generates[k] === e) out = k; });
  return out;
}
function elementSectionHtml(pillarChars, hasHour) {
  const counts = {};
  ELEM_ORDER.forEach(function (e) { counts[e] = 0; });
  pillarChars.forEach(function (item) { counts[item.elem]++; });
  const total = pillarChars.length;
  const vals = ELEM_ORDER.map(function (e) { return counts[e]; });
  const max = Math.max.apply(null, vals), min = Math.min.apply(null, vals);
  const strong = ELEM_ORDER.filter(function (e) { return counts[e] === max; });
  const weak = ELEM_ORDER.filter(function (e) { return counts[e] === min; });
  let bars = '';
  ELEM_ORDER.forEach(function (e) {
    const pct = total ? counts[e] / total * 100 : 0;
    bars += '<div class="elem-row"><span class="elem-name">' + elemLabel(e) + '</span>'
      + '<span class="elem-track"><span class="elem-fill elem-fill--' + ELEM_EN[e] + '" style="width:' + Math.round(pct) + '%"></span></span>'
      + '<span class="elem-count">' + counts[e] + '개 · ' + (Math.round(pct * 10) / 10) + '%</span></div>';
  });
  let lead = '가장 강한 오행은 ' + strong.map(elemLabel).join('·') + ' ' + max + '개, 가장 적은 오행은 ' + weak.map(elemLabel).join('·') + ' ' + min + '개입니다.';
  lead += hasHour ? ' (사주 8글자 기준)' : ' (출생 시각을 몰라 시주를 뺀 6글자 기준)';
  const paras = [];
  weak.forEach(function (e) {
    const gen = generatingElem(e);
    if (counts[e] === 0) {
      paras.push('부족한 ' + elemLabel(e) + ' 오행은 ' + elemLabel(gen) + ' 기운에서 생겨납니다. ' + INTERP.elements[e].advice);
    } else {
      paras.push('상대적으로 약한 ' + elemLabel(e) + ' 오행은 ' + elemLabel(gen) + ' 기운으로 채워 주면 좋습니다. ' + INTERP.elements[e].advice);
    }
  });
  if (max >= 3) {
    const ctrl = INTERP.controls[strong[0]];
    paras.push('강한 ' + strong.map(elemLabel).join('·') + ' 기운이 넘치므로, ' + elemLabel(ctrl) + ' 기운을 의식해 균형을 잡아 보세요. ' + INTERP.elements[ctrl].advice);
  }
  return '<div class="detail-block element-card"><h3 class="detail-title">오행(五行) 분포 <span class="detail-sub">' + total + '글자 기준</span></h3>'
    + '<div class="elem-bars" role="img" aria-label="오행 분포 막대">' + bars + '</div>'
    + '<p class="detail-lead">' + lead + '</p>'
    + paras.map(function (t) { return '<p class="detail-text">' + t + '</p>'; }).join('')
    + '</div>';
}
function stemSectionHtml(dayStem) {
  const stem = STEMS[dayStem];
  const info = INTERP.stems[stem];
  const el = INTERP.elements[info.element];
  return '<div class="detail-block stem-card"><h3 class="detail-title">일간(日干) 풀이 — ' + stem + el.hanja + ' · ' + info.title + '</h3>'
    + '<div class="keyword-list">' + info.keywords.map(function (k) { return '<span class="keyword-chip">' + k + '</span>'; }).join('') + '</div>'
    + '<p class="detail-lead">' + info.summary + '</p>'
    + '<dl class="detail-list">'
    + '<div><dt>강점</dt><dd>' + info.strengths + '</dd></div>'
    + '<div><dt>대인·일 스타일</dt><dd>' + info.social + '</dd></div>'
    + '<div><dt>주의할 점</dt><dd>' + info.caution + '</dd></div>'
    + '<div><dt>보완 조언</dt><dd>' + el.advice + '</dd></div>'
    + '</dl></div>';
}
function zodiacSectionHtml(zodiac, zb) {
  const info = INTERP.zodiacs[zodiac];
  return '<div class="detail-block zodiac-info-card"><h3 class="detail-title">' + zodiac + '띠(' + BRANCH_HANJA[zb] + ') 기본 성향</h3>'
    + '<div class="keyword-list">' + info.keywords.map(function (k) { return '<span class="keyword-chip">' + k + '</span>'; }).join('') + '</div>'
    + '<p class="detail-text">' + info.personality + '</p>'
    + '<h4 class="detail-h4">2026년(병오년 · 말의 해) 흐름</h4><p class="detail-text">' + info.year2026 + '</p>'
    + '<h4 class="detail-h4">2027년(정미년 · 양의 해) 흐름</h4><p class="detail-text">' + info.year2027 + '</p>'
    + '</div>';
}
function samjaeSectionHtml(zb, refYear) {
  const base = samjaeInfo(zb, refYear);
  if (!base) return '';
  let sj = base;
  if (refYear > base['날삼재']) sj = { '들삼재': base['들삼재'] + 12, '울삼재': base['울삼재'] + 12, '날삼재': base['날삼재'] + 12 };
  let stage = null;
  SAMJAE_STAGES.forEach(function (st) { if (sj[st] === refYear) stage = st; });
  const rows = SAMJAE_STAGES.map(function (st) {
    const info = INTERP.samjae[st];
    const current = sj[st] === refYear;
    return '<div class="samjae-row' + (current ? ' is-current' : '') + '"><dt>' + st + ' · ' + sj[st] + '년' + (current ? ' (올해)' : '') + '</dt><dd>' + info.meaning + '</dd></div>';
  }).join('');
  let head, body = '';
  if (stage) {
    head = '<p class="detail-lead">' + refYear + '년은 ' + stage + '에 해당합니다.</p>';
    body = '<div class="callout callout--warn"><span class="callout-title">' + stage + ' 마음가짐</span><p>' + INTERP.samjae[stage].mindset + '</p></div>';
  } else if (refYear < sj['들삼재']) {
    head = '<p class="detail-lead">' + refYear + '년은 삼재 기간이 아닙니다. 다음 삼재는 ' + sj['들삼재'] + '년(들삼재)부터 ' + sj['날삼재'] + '년(날삼재)까지입니다.</p>';
  } else {
    head = '<p class="detail-lead">' + refYear + '년은 삼재 기간이 아닙니다.</p>';
  }
  return '<div class="detail-block samjae-card"><h3 class="detail-title">삼재(三災) 안내 <span class="detail-sub">' + refYear + '년 기준</span></h3>'
    + head + body
    + '<dl class="detail-list samjae-list">' + rows + '</dl>'
    + '<p class="detail-text">삼재는 전통 상징으로 풀이한 참고용 안내입니다. 지나친 걱정보다 평소의 건강과 관계, 재정 관리에 마음을 쓰면 충분합니다.</p>'
    + '</div>';
}
function setErr(id, ok, msg) { return setFieldError(id, !ok, msg); }
form.addEventListener('submit', function (e) {
  e.preventDefault();
  if (!TABLE) return;
  const cal = calSel.value;
  const y = intVal('year'), mo = intVal('month'), da = intVal('day');
  let ok = true;
  if (!Number.isInteger(y) || y < 1900 || y > 2050) { ok = setErr('year', false, '1900~2050년 사이의 연도를 입력해 주세요.') && ok; }
  else setFieldError('year', false);
  if (!Number.isInteger(mo) || mo < 1 || mo > 12) { ok = setErr('month', false, '1~12 사이의 월을 입력해 주세요.') && ok; }
  else setFieldError('month', false);
  const maxDay = cal === 'lunar' ? 30 : 31;
  if (!Number.isInteger(da) || da < 1 || da > maxDay) { ok = setErr('day', false, cal === 'lunar' ? '음력 일은 1~30 사이로 입력해 주세요.' : '1~31 사이의 일을 입력해 주세요.') && ok; }
  else setFieldError('day', false);
  const hourRaw = hourSel.value;
  const hourKnown = hourRaw !== '';
  const hour = hourKnown ? Number(hourRaw) : null;
  if (hourKnown && (!Number.isInteger(hour) || hour < 0 || hour > 23)) { ok = setErr('hour', false, '0~23 사이의 시를 선택해 주세요.') && ok; }
  else setFieldError('hour', false);
  let minute = 0;
  if (hourKnown) {
    minute = intVal('minute');
    if (!Number.isInteger(minute) || minute < 0 || minute > 59) { ok = setErr('minute', false, '0~59 사이의 분을 입력해 주세요.') && ok; }
    else setFieldError('minute', false);
  } else setFieldError('minute', false);
  if (!ok) { resultCard.hidden = true; return; }

  let idx = -1;
  if (cal === 'solar') {
    const dt = new Date(Date.UTC(y, mo - 1, da));
    if (dt.getUTCFullYear() !== y || dt.getUTCMonth() !== mo - 1 || dt.getUTCDate() !== da) {
      setFieldError('day', true, '존재하지 않는 날짜입니다. 월·일을 확인해 주세요.');
      resultCard.hidden = true;
      return;
    }
    idx = dayIndexFromYmd(TABLE, y, mo, da);
    if (idx < 0 || idx >= TABLE.days) { setFieldError('year', true, '1900~2050년 사이만 지원합니다.'); resultCard.hidden = true; return; }
  } else {
    idx = findLunarIndex(TABLE, y, mo, !!leapBox.checked, da);
    if (idx < 0) {
      setFieldError('day', true, '해당 음력 날짜가 없거나 1900~2050년 양력 범위를 벗어났습니다. 윤달 여부를 확인해 주세요.');
      resultCard.hidden = true;
      return;
    }
  }
  const s = ymdFromIndex(TABLE, idx);
  const sy = s[0], sm = s[1], sd = s[2];
  const b = idx * 4;
  const leap = !!(TABLE.bytes[b] & 0x80);
  const lm = TABLE.bytes[b] & 0x7f;
  const ld = TABLE.bytes[b + 1];
  let yp = TABLE.bytes[b + 2];
  let mp = TABLE.bytes[b + 3];
  if (hourKnown) {
    const tr = TABLE.trMap[idx];
    if (tr && (hour * 60 + minute) >= tr.minute) { yp = tr.year; mp = tr.month; }
  }
  const dp = ((jdn(sy, sm, sd) + 49) % 60 + 60) % 60;
  const hp = hourKnown ? hourPillarIdx(dp, hour) : null;
  const lunarYear = lunarYearOf(sy, sm, lm);
  const zb = zodiacBranchOfLunarYear(lunarYear);
  const zodiac = ZODIAC_ORDER[zb];
  const dayStem = dp % 10;
  resultValue.textContent = TABLE.ganzhi[yp] + ' ' + TABLE.ganzhi[mp] + ' ' + TABLE.ganzhi[dp] + (hp === null ? ' —' : ' ' + TABLE.ganzhi[hp]);
  resultSub.textContent = hourKnown ? '년주 · 월주 · 일주 · 시주' : '년주 · 월주 · 일주 (출생 시각 모름)';
  setSummary(resultValue.textContent, resultSub.textContent);
  rowsBox.textContent = '';
  addRow('양력', sy + '-' + String(sm).padStart(2, '0') + '-' + String(sd).padStart(2, '0'));
  addRow('음력', lunarYear + '-' + String(lm).padStart(2, '0') + '-' + String(ld).padStart(2, '0') + (leap ? ' (윤달)' : ''));
  addRow('띠', zodiac + '띠 (' + BRANCH_HANJA[zb] + ')');
  addRow('일간', STEMS[dayStem] + ' · ' + ELEMENTS[dayStem]);
  const refYear = Number(todayKst().slice(0, 4));
  let sj = samjaeInfo(zb, refYear);
  if (sj && refYear > sj['날삼재']) sj = { '들삼재': sj['들삼재'] + 12, '울삼재': sj['울삼재'] + 12, '날삼재': sj['날삼재'] + 12 };
  if (sj) {
    let stage = '';
    SAMJAE_STAGES.forEach(function (st) { if (sj[st] === refYear) stage = st; });
    addRow(refYear + '년 삼재', stage ? stage + ' 해당' : '해당 없음 (다음 삼재 ' + sj['들삼재'] + '~' + sj['날삼재'] + '년)');
  }
  if (hourKnown) addRow('출생 시각', String(hour).padStart(2, '0') + ':' + String(minute).padStart(2, '0') + ' (시주 ' + TABLE.ganzhi[hp] + ')');
  const pillarChars = [];
  [yp, mp, dp].forEach(function (p) {
    const gz = TABLE.ganzhi[p];
    pillarChars.push({ ch: gz[0], elem: stemElem(gz[0]) }, { ch: gz[1], elem: branchElem(gz[1]) });
  });
  if (hp !== null) {
    const gzh = TABLE.ganzhi[hp];
    pillarChars.push({ ch: gzh[0], elem: stemElem(gzh[0]) }, { ch: gzh[1], elem: branchElem(gzh[1]) });
  }
  const detailBox = document.getElementById('saju-detail');
  if (detailBox) {
    detailBox.innerHTML = elementSectionHtml(pillarChars, hourKnown) + stemSectionHtml(dayStem) + zodiacSectionHtml(zodiac, zb) + samjaeSectionHtml(zb, refYear);
  }
  resultCard.hidden = false;
});
form.addEventListener('reset', function () {
  setTimeout(function () {
    ['year','month','day','hour','minute'].forEach(function (id) { setFieldError(id, false); });
    syncCalendar(); syncHour(); resultCard.hidden = true;
    const db = document.getElementById('saju-detail');
    if (db) db.innerHTML = '';
    if (DEFAULT_SUMMARY) setSummary(DEFAULT_SUMMARY.value, DEFAULT_SUMMARY.sub);
  }, 0);
});
calSel.addEventListener('change', function () { syncCalendar(); setFieldError('day', false); });
hourSel.addEventListener('change', function () { syncHour(); setFieldError('minute', false); });
loadTable().then(function (t) {
  TABLE = t;
  syncCalendar(); syncHour();
}).catch(function () {
  const box = document.getElementById('data-load-error');
  if (box) box.hidden = false;
});
"""

_SAJU_FIELDS = """
    <div class="field">
      <label for="calendar">달력 구분</label>
      <select class="select" id="calendar" name="calendar" aria-describedby="calendar-hint">
        <option value="solar" selected>양력(태양력)</option>
        <option value="lunar">음력</option>
      </select>
      <p class="hint" id="calendar-hint">생년월일을 양력으로 아는지 음력으로 아는지 선택하세요.</p>
    </div>
    <div class="field">
      <label for="year">출생 연도</label>
      <input class="input" id="year" name="year" type="number" inputmode="numeric" autocomplete="off" min="1900" max="2050" step="1" value="1992" placeholder="예: 1992" aria-describedby="year-hint year-error" aria-invalid="false" required>
      <p class="hint" id="year-hint">1900~2050년까지 지원합니다.</p>
      <p class="error" id="year-error" hidden>1900~2050년 사이의 연도를 입력해 주세요.</p>
    </div>
    <div class="field">
      <label for="month">출생 월</label>
      <input class="input" id="month" name="month" type="number" inputmode="numeric" autocomplete="off" min="1" max="12" step="1" value="9" placeholder="예: 9" aria-describedby="month-hint month-error" aria-invalid="false" required>
      <p class="hint" id="month-hint">1~12월</p>
      <p class="error" id="month-error" hidden>1~12 사이의 월을 입력해 주세요.</p>
    </div>
    <div class="field">
      <label for="day">출생 일</label>
      <input class="input" id="day" name="day" type="number" inputmode="numeric" autocomplete="off" min="1" max="31" step="1" value="17" placeholder="예: 17" aria-describedby="day-hint day-error" aria-invalid="false" required>
      <p class="hint" id="day-hint">양력 1~31일, 음력 1~30일</p>
      <p class="error" id="day-error" hidden>1~31 사이의 일을 입력해 주세요.</p>
    </div>
    <div class="field" id="leap-field" hidden>
      <label class="check-field" for="leap"><input type="checkbox" id="leap" name="leap"> 음력 윤달(윤월)입니다</label>
      <p class="hint" id="leap-hint">음력에 윤달이 끼어 있으면 체크하세요. 없는 윤달을 고르면 계산하지 않습니다.</p>
    </div>
    <div class="field">
      <label for="hour">출생 시각(시)</label>
      <select class="select" id="hour" name="hour" aria-describedby="hour-hint">
        <option value="">모름 (시주 없이 계산)</option>
        <option value="0">0시 (자시)</option><option value="1">1시 (축시)</option><option value="2">2시 (축시)</option>
        <option value="3">3시 (인시)</option><option value="4">4시 (인시)</option><option value="5">5시 (묘시)</option>
        <option value="6">6시 (묘시)</option><option value="7">7시 (진시)</option><option value="8">8시 (진시)</option>
        <option value="9">9시 (사시)</option><option value="10">10시 (사시)</option><option value="11">11시 (오시)</option>
        <option value="12" selected>12시 (오시)</option><option value="13">13시 (미시)</option><option value="14">14시 (미시)</option>
        <option value="15">15시 (신시)</option><option value="16">16시 (신시)</option><option value="17">17시 (유시)</option>
        <option value="18">18시 (유시)</option><option value="19">19시 (술시)</option><option value="20">20시 (술시)</option>
        <option value="21">21시 (해시)</option><option value="22">22시 (해시)</option><option value="23">23시 (자시)</option>
      </select>
      <p class="hint" id="hour-hint">모르면 비워 두세요. 시주는 일간과 출생 시각으로 계산합니다.</p>
      <p class="error" id="hour-error" hidden>0~23 사이의 시를 선택해 주세요.</p>
    </div>
    <div class="field">
      <label for="minute">출생 시각(분)</label>
      <input class="input" id="minute" name="minute" type="number" inputmode="numeric" autocomplete="off" min="0" max="59" step="1" value="0" placeholder="예: 30" aria-describedby="minute-hint minute-error" aria-invalid="false">
      <p class="hint" id="minute-hint">시각을 아는 경우에만 입력하세요. 절기일에는 분까지 반영합니다.</p>
      <p class="error" id="minute-error" hidden>0~59 사이의 분을 입력해 주세요.</p>
    </div>
"""

_SAJU_EXTRA = """
<section class="block" aria-labelledby="saju-guide-heading">
  <div class="block-head"><h2 id="saju-guide-heading">사주·만세력 계산 기준</h2></div>
  <p>출생 연도·월·일·시로 사주 네 기둥(년주·월주·일주·시주)을 계산합니다. 연주와 월주는 <strong>절기(입춘 등)</strong> 기준이고, 띠는 음력 설 기준입니다. 1900~2050년 범위 밖의 날짜는 계산하지 않습니다.</p>
  <ul>
    <li><strong>오행 분포</strong>: 사주 8글자(시각을 모르면 6글자)를 목·화·토·금·수로 나눠 막대와 비율로 보여 주고, 가장 강한 오행과 부족한 오행의 보완 조언을 함께 풀어 줍니다.</li>
    <li><strong>일간 풀이</strong>: 태어난 날 천간(甲~癸)의 성격 키워드, 강점, 대인·일 스타일, 주의할 점을 상세히 설명합니다.</li>
    <li><strong>띠 성향·흐름</strong>: 띠별 기본 성향과 2026~2027년 흐름 요약을 보여 줍니다.</li>
    <li><strong>삼재 안내</strong>: 태어난 해 띠 기준으로 들삼재·울삼재·날삼재 3년을 계산해 현재 연도와 비교하고, 해당 시기의 의미와 마음가짐을 안내합니다.</li>
    <li>양력·음력 변환과 24절기 기준 사주 계산은 <code>lunar-python 1.5.0</code>으로 미리 만든 기준표를 브라우저에서 조회합니다.</li>
    <li>음력 날짜는 윤달(윤월) 여부를 반드시 함께 선택하세요. 해당 연도에 없는 윤달을 고르면 오류를 표시합니다.</li>
    <li><strong>23시(자시) 일주 전환 정책</strong>: 생활콕은 일주(日柱)가 자정(00:00)에 바뀌는 조자시설을 따릅니다. 그래서 23:00~23:59 출생은 일주를 출생일 그대로 두고, 시주(時柱)만 다음 날 일간(日干) 기준의 자시(子時)로 계산합니다. 이 기준은 사주 계산 엔진(lunar-python 1.5.0)의 sect=2 설정으로 고정했습니다.</li>
    <li>입력값은 서버로 전송되거나 저장되지 않고 브라우저 안에서만 계산됩니다.</li>
  </ul>
  <p>사주 풀이는 전통 상징을 바탕으로 한 재미·참고용 정보이며, 의료·법률·재무 등 중요한 결정의 근거가 아닙니다.</p>
  <p><a href="/fortune/daily/">오늘의 운세 보기</a> · <a href="/fortune/dream/">꿈해몽 검색기</a></p>
</section>
<p class="error" id="data-load-error" hidden>사주 기준 데이터를 불러오지 못했습니다. 잠시 후 새로고침해 주세요.</p>
"""


# ---------------------------------------------------------------------------
# 3) 꿈해몽 검색기
# ---------------------------------------------------------------------------
_DREAM_JS_TEMPLATE = r"""
function setSummary(value, sub) {
  const v = document.getElementById('tool-summary-value');
  const s = document.getElementById('tool-summary-sub');
  if (v && value != null) v.textContent = value;
  if (s && sub != null) s.textContent = sub;
}
const DREAMS = __DREAM_DATA__;
const catSel = document.getElementById('category');
const kwInput = document.getElementById('keyword');
const form = document.getElementById('tool-form');
const resultCard = document.getElementById('tool-result');
const resultValue = document.getElementById('tool-result-value');
const resultSub = document.getElementById('tool-result-sub');
const listBox = document.getElementById('dream-list');
const countLive = document.getElementById('dream-count');
let timer = null;
function esc(s) {
  return String(s).replace(/[&<>"']/g, function (c) { return { '&':'&amp;','<':'&lt;','>':'&gt;','"':'&quot;',"'":'&#39;' }[c]; });
}
function haystack(d) {
  const sits = (d.situations || []).map(function (s) { return s.title + ' ' + s.type + ' ' + s.meaning + ' ' + s.advice; }).join(' ');
  return (d.category + ' ' + d.keyword + ' ' + d.base_meaning + ' ' + (d.summary || '') + ' ' + (d.advice || '') + ' ' + (d.variations || []).join(' ') + ' ' + sits).toLowerCase();
}
function typeBadge(t) {
  const cls = t === '길몽' ? 'badge-success' : (t === '주의몽' ? 'badge-danger' : 'badge-wait');
  return '<span class="badge ' + cls + '">' + esc(t) + '</span>';
}
function renderDreamItem(d, open) {
  const sits = (d.situations || []).map(function (s) {
    return '<li class="dream-situation">'
      + '<p class="dream-sit-head">' + typeBadge(s.type) + ' <span class="dream-sit-title">' + esc(s.title) + '</span></p>'
      + '<p class="dream-sit-meaning">' + esc(s.meaning) + '</p>'
      + '<p class="dream-sit-advice"><strong>조언</strong> · ' + esc(s.advice) + '</p>'
      + '</li>';
  }).join('');
  return '<li class="post-item dream-item">'
    + '<details class="dream-acc"' + (open ? ' open' : '') + '>'
    + '<summary class="dream-summary-bar">'
    + '<span class="post-item-meta"><span class="badge">' + esc(d.category) + '</span> <span class="dream-count-badge">상황별 해몽 ' + (d.situations || []).length + '가지</span></span>'
    + '<span class="post-item-title dream-title">' + esc(d.keyword) + ' 꿈</span>'
    + '<span class="post-item-desc dream-summary-desc"><strong>상징 의미</strong> · ' + esc(d.base_meaning) + '</span>'
    + '</summary>'
    + '<div class="dream-body">'
    + '<p class="dream-intro">' + esc(d.summary || '') + '</p>'
    + '<ul class="dream-situations">' + sits + '</ul>'
    + '<div class="callout callout--tip dream-advice"><span class="callout-title">현실 조언</span><p>' + esc(d.advice || '') + '</p></div>'
    + '</div></details></li>';
}
function search() {
  const cat = catSel.value;
  const q = (kwInput.value || '').trim().toLowerCase();
  const terms = q ? q.split(/\s+/) : [];
  const out = DREAMS.filter(function (d) {
    if (cat !== '전체' && d.category !== cat) return false;
    const h = haystack(d);
    for (let i = 0; i < terms.length; i++) if (h.indexOf(terms[i]) < 0) return false;
    return true;
  });
  resultCard.hidden = false;
  resultValue.textContent = out.length + '개 상징';
  resultSub.textContent = q ? ('“' + kwInput.value.trim() + '” 검색 결과' + (cat !== '전체' ? ' · ' + cat : '')) : (cat === '전체' ? '전체 꿈 상징을 모두 보여 줍니다.' : cat + ' 분류 전체');
  setSummary(resultValue.textContent, resultSub.textContent);
  if (countLive) countLive.textContent = out.length + '건의 꿈 상징이 검색되었습니다.';
  if (!out.length) {
    listBox.innerHTML = '<li class="post-item"><p class="post-item-title">검색 결과가 없습니다</p><p class="post-item-desc">다른 키워드(예: 돼지, 뱀, 이, 물)나 카테고리로 검색해 보세요. 보편 상징 24종을 수록하고 있습니다.</p></li>';
    return;
  }
  listBox.innerHTML = out.map(function (d) { return renderDreamItem(d, out.length <= 4); }).join('');
}
function schedule() {
  if (timer) clearTimeout(timer);
  timer = setTimeout(search, 150);
}
form.addEventListener('submit', function (e) { e.preventDefault(); if (timer) clearTimeout(timer); search(); });
kwInput.addEventListener('input', schedule);
catSel.addEventListener('change', search);
form.addEventListener('reset', function () {
  setTimeout(function () { search(); kwInput.focus(); }, 0);
});
search();
"""

_DREAM_FIELDS = """
    <div class="field">
      <label for="category">카테고리</label>
      <select class="select" id="category" name="category" aria-describedby="category-hint">
        <option value="전체" selected>전체</option>
        <option value="동물">동물</option><option value="자연">자연</option><option value="신체">신체</option>
        <option value="물품">물품</option><option value="음식">음식</option><option value="인물">인물</option><option value="장소">장소</option>
      </select>
      <p class="hint" id="category-hint">동물·자연·신체·물품·음식·인물·장소 7개 분류입니다.</p>
    </div>
    <div class="field">
      <label for="keyword">키워드·상황 검색</label>
      <input class="input" id="keyword" name="keyword" type="search" autocomplete="off" list="dream-keywords" maxlength="40" placeholder="예: 돼지, 이 빠지는, 물" aria-describedby="keyword-hint">
      <datalist id="dream-keywords">__DREAM_OPTIONS__</datalist>
      <p class="hint" id="keyword-hint">꿈에서 본 대상이나 상황을 입력하면 실시간으로 찾아 줍니다.</p>
    </div>
"""

_DREAM_EXTRA = """
<section class="block" aria-labelledby="dream-list-heading">
  <div class="block-head"><h2 id="dream-list-heading">꿈 상징 찾아보기</h2></div>
  <p class="visually-hidden" id="dream-count" aria-live="polite"></p>
  <ul class="post-list" id="dream-list" aria-live="off"></ul>
</section>
<section class="block" aria-labelledby="dream-guide-heading">
  <div class="block-head"><h2 id="dream-guide-heading">꿈해몽 검색기 안내</h2></div>
  <p>꿈에서 자주 나타나는 보편 상징 24종을 동물·자연·신체·물품·음식·인물·장소로 나눠 정리했습니다. 각 상징마다 <strong>상황별 세부 해몽 3~4가지</strong>(길몽·주의몽·중립 구분)와 <strong>현실 조언</strong>을 아코디언으로 자세히 보여 주므로, 기억나는 장면을 키워드로 검색해 보세요.</p>
  <ul>
    <li>특정 꿈해몽 책이나 다른 사이트의 본문을 복사하지 않고, 널리 알려진 전통 상징을 생활콕이 직접 정리했습니다.</li>
    <li>검색어는 서버로 전송되지 않으며 브라우저 안에서만 필터링합니다.</li>
    <li>꿈해몽은 재미와 참고를 위한 상징 해석이며, 건강·재산·관계 등 중요한 판단의 근거가 아닙니다.</li>
  </ul>
  <p><a href="/fortune/daily/">오늘의 운세 보기</a> · <a href="/fortune/saju/">간편 사주·만세력</a></p>
</section>
"""


# ---------------------------------------------------------------------------
# 4) 예적금 이자 계산기
# ---------------------------------------------------------------------------
_DEPOSIT_JS = r"""
function setSummary(value, sub) {
  const v = document.getElementById('tool-summary-value');
  const s = document.getElementById('tool-summary-sub');
  if (v && value != null) v.textContent = value;
  if (s && sub != null) s.textContent = sub;
}
const form = document.getElementById('tool-form');
const resultCard = document.getElementById('tool-result');
const resultValue = document.getElementById('tool-result-value');
const resultSub = document.getElementById('tool-result-sub');
const rowsBox = document.getElementById('deposit-rows');
const summaryBox = document.getElementById('tool-summary');
const DEFAULT_SUMMARY = summaryBox
  ? { value: document.getElementById('tool-summary-value').textContent, sub: document.getElementById('tool-summary-sub').textContent }
  : null;
function numVal(id) {
  const raw = (document.getElementById(id).value || '').trim().replace(/,/g, '');
  if (raw === '') return NaN;
  if (!/^-?\d+(\.\d+)?$/.test(raw)) return NaN;
  return Number(raw);
}
function mode() {
  const c = form.querySelector('input[name="mode"]:checked');
  return c ? c.value : 'deposit';
}
function syncMode() {
  const m = mode();
  document.getElementById('principal-field').hidden = m !== 'deposit';
  document.getElementById('monthly-field').hidden = m !== 'saving';
}
function won(n) { return Math.round(n).toLocaleString('ko-KR') + '원'; }
function err(id, on, msg) {
  const input = document.getElementById(id);
  const box = document.getElementById(id + '-error');
  const field = input.closest('.field');
  input.setAttribute('aria-invalid', on ? 'true' : 'false');
  field.classList.toggle('is-invalid', !!on);
  box.hidden = !on;
  if (on && msg) box.textContent = msg;
  return !on;
}
function addRow(label, value) {
  const row = document.createElement('div');
  row.className = 'result-row';
  const l = document.createElement('span'); l.className = 'result-row-label'; l.textContent = label;
  const v = document.createElement('span'); v.className = 'result-row-value'; v.textContent = value;
  row.appendChild(l); row.appendChild(v);
  rowsBox.appendChild(row);
}
function renderCompare(deposited, interest, months, selected) {
  const box = document.getElementById('deposit-compare');
  if (!box) return;
  const types = [
    { key: '15.4', name: '일반과세', note: '이자소득세 14% + 지방소득세 1.4%' },
    { key: '9.9', name: '세금우대', note: '소득세 9% + 지방소득세 0.9%' },
    { key: '0', name: '비과세', note: 'ISA·비과세종합저축 등' }
  ];
  const rows = types.map(function (t) {
    const r = Number(t.key);
    const tx = Math.floor(interest * r / 100);
    const after = interest - tx;
    const tot = Math.round(deposited + after);
    const sel = selected === t.key;
    return '<tr' + (sel ? ' class="is-selected"' : '') + '>'
      + '<td>' + t.name + ' ' + r + '%' + (sel ? '<span class="compare-badge">선택</span>' : '') + '<span class="compare-note-cell">' + t.note + '</span></td>'
      + '<td data-label="세금">' + (tx === 0 ? won(0) : '-' + won(tx)) + '</td>'
      + '<td data-label="세후 이자">' + won(after) + '</td>'
      + '<td data-label="실수령액">' + won(tot) + '</td>'
      + '</tr>';
  }).join('');
  const selType = types.filter(function (t) { return t.key === selected; })[0] || null;
  box.innerHTML = ''
    + '<div class="compare-wrap">'
    + '<div class="table-wrap">'
    + '<table class="compare-table">'
    + '<caption>과세 유형 3종 비교 · ' + months + '개월 기준 (세금 원 미만 절사)</caption>'
    + '<thead><tr><th scope="col">과세 유형</th><th scope="col">세금</th><th scope="col">세후 이자</th><th scope="col">실수령액</th></tr></thead>'
    + '<tbody>' + rows + '</tbody>'
    + '</table></div>'
    + '<p class="compare-note">' + (selType ? '현재 선택한 ' + selType.name + '(' + selType.key + '%) 기준 결과입니다. ' : '') + '세율이 낮을수록 세후 이자와 실수령액이 늘어납니다. 비과세·세금우대는 상품 요건을 충족할 때만 적용됩니다.</p>'
    + '</div>';
}
form.addEventListener('change', function (e) {
  if (e.target.name === 'mode') {
    syncMode();
    err('principal', false); err('monthly', false);
  }
});
form.addEventListener('input', function (e) {
  if (e.target.id === 'principal' || e.target.id === 'monthly' || e.target.id === 'months' || e.target.id === 'rate') {
    err(e.target.id, false);
  }
});
form.addEventListener('submit', function (e) {
  e.preventDefault();
  const m = mode();
  let ok = true;
  let principal = 0, monthly = 0;
  if (m === 'deposit') {
    principal = numVal('principal');
    if (!Number.isFinite(principal) || principal <= 0 || principal > 10000000000) {
      ok = err('principal', true, '0보다 크고 100억 원 이하인 금액을 입력해 주세요.') && ok;
    } else err('principal', false);
    err('monthly', false);
  } else {
    monthly = numVal('monthly');
    if (!Number.isFinite(monthly) || monthly <= 0 || monthly > 100000000) {
      ok = err('monthly', true, '0보다 크고 1억 원 이하인 금액을 입력해 주세요.') && ok;
    } else err('monthly', false);
    err('principal', false);
  }
  const months = numVal('months');
  if (!Number.isInteger(months) || months < 1 || months > 120) {
    ok = err('months', true, '1~120 사이의 개월 수를 입력해 주세요.') && ok;
  } else err('months', false);
  const rate = numVal('rate');
  if (!Number.isFinite(rate) || rate < 0 || rate > 20) {
    ok = err('rate', true, '0~20% 사이의 연이율을 입력해 주세요.') && ok;
  } else err('rate', false);
  if (!ok) { resultCard.hidden = true; return; }

  const taxSel = document.getElementById('tax');
  const taxRate = Number(taxSel.value);
  const taxLabels = { '15.4': '일반과세 15.4%', '0': '비과세 0%', '9.9': '세금우대 9.9%' };
  const taxName = taxLabels[taxSel.value] || taxSel.options[taxSel.selectedIndex].textContent;
  let deposited, interest;
  if (m === 'deposit') {
    deposited = principal;
    interest = principal * (rate / 100) * (months / 12);
  } else {
    deposited = monthly * months;
    interest = monthly * (rate / 100 / 12) * (months * (months + 1) / 2);
  }
  interest = Math.round(interest);
  // 세금은 원 단위 미만을 버림(절사)한다.
  const tax = Math.floor(interest * taxRate / 100);
  const afterTax = interest - tax;
  const total = Math.round(deposited + afterTax);
  rowsBox.textContent = '';
  addRow('납입 원금 합계', won(deposited));
  addRow('세전 이자', won(interest));
  addRow('세금 (' + taxName + ')', '-' + won(tax));
  addRow('세후 이자', won(afterTax));
  const monthlyAvg = Math.floor(afterTax / months);
  const avgBalance = m === 'deposit' ? deposited : monthly * (months + 1) / 2;
  const annualYield = avgBalance > 0 ? (afterTax / avgBalance) / (months / 12) * 100 : 0;
  addRow('월평균 세후 이자', won(monthlyAvg) + ' (세후 이자 ÷ ' + months + '개월, 원 미만 절사)');
  addRow('실질 연 수익률(세후)', annualYield.toFixed(2) + '% (' + (m === 'deposit' ? '원금' : '평균 예치 잔액') + ' 기준 연환산)');
  resultValue.textContent = won(total);
  resultSub.textContent = (m === 'deposit' ? '목돈 예금 · 단리 · ' : '매월 적금 · 단리 · ') + months + '개월 · 연 ' + rate + '% · ' + taxName + ' · 세금 원 미만 절사';
  setSummary(resultValue.textContent, resultSub.textContent);
  renderCompare(deposited, interest, months, taxSel.value);
  resultCard.hidden = false;
});
form.addEventListener('reset', function () {
  setTimeout(function () {
    ['principal','monthly','months','rate'].forEach(function (id) { err(id, false); });
    resultCard.hidden = true;
    syncMode();
    const cmp = document.getElementById('deposit-compare');
    if (cmp) cmp.innerHTML = '';
    if (DEFAULT_SUMMARY) setSummary(DEFAULT_SUMMARY.value, DEFAULT_SUMMARY.sub);
  }, 0);
});
syncMode();
"""

_DEPOSIT_FIELDS = """
    <fieldset class="field">
      <legend class="field-label">계산 방식</legend>
      <label class="check-field" for="mode-deposit"><input type="radio" id="mode-deposit" name="mode" value="deposit" checked> 목돈 예금 (원금을 한 번에 예치)</label>
      <label class="check-field" for="mode-saving"><input type="radio" id="mode-saving" name="mode" value="saving"> 적금 (매월 같은 금액 납입)</label>
    </fieldset>
    <div class="field" id="principal-field">
      <label for="principal">원금</label>
      <input class="input" id="principal" name="principal" type="number" inputmode="numeric" autocomplete="off" min="1" max="10000000000" step="10000" value="10000000" placeholder="예: 10000000" aria-describedby="principal-hint principal-error" aria-invalid="false">
      <p class="hint" id="principal-hint">한 번에 예치할 원금(원). 최대 100억 원</p>
      <p class="error" id="principal-error" hidden>0보다 크고 100억 원 이하인 금액을 입력해 주세요.</p>
    </div>
    <div class="field" id="monthly-field" hidden>
      <label for="monthly">월 납입액</label>
      <input class="input" id="monthly" name="monthly" type="number" inputmode="numeric" autocomplete="off" min="1" max="100000000" step="10000" placeholder="예: 500000" aria-describedby="monthly-hint monthly-error" aria-invalid="false">
      <p class="hint" id="monthly-hint">매월 납입할 금액(원). 최대 1억 원</p>
      <p class="error" id="monthly-error" hidden>0보다 크고 1억 원 이하인 금액을 입력해 주세요.</p>
    </div>
    <div class="field">
      <label for="months">기간(개월)</label>
      <input class="input" id="months" name="months" type="number" inputmode="numeric" autocomplete="off" min="1" max="120" step="1" value="12" placeholder="예: 12" aria-describedby="months-hint months-error" aria-invalid="false" required>
      <p class="hint" id="months-hint">1~120개월(최대 10년) 사이로 입력하세요.</p>
      <p class="error" id="months-error" hidden>1~120 사이의 개월 수를 입력해 주세요.</p>
    </div>
    <div class="field">
      <label for="rate">연이율(%)</label>
      <input class="input" id="rate" name="rate" type="number" inputmode="decimal" autocomplete="off" min="0" max="20" step="0.01" value="3.5" placeholder="예: 3.5" aria-describedby="rate-hint rate-error" aria-invalid="false" required>
      <p class="hint" id="rate-hint">약정 연이율을 %로 입력하세요. (0~20%)</p>
      <p class="error" id="rate-error" hidden>0~20% 사이의 연이율을 입력해 주세요.</p>
    </div>
    <div class="field">
      <label for="tax">과세유형</label>
      <select class="select" id="tax" name="tax" aria-describedby="tax-hint">
        <option value="15.4" selected>일반과세 (15.4%)</option>
        <option value="0">비과세 (0%)</option>
        <option value="9.9">세금우대 (9.9%)</option>
      </select>
      <p class="hint" id="tax-hint">일반과세는 이자소득세 14% + 지방소득세 1.4%입니다. 세금우대 9.9%는 상호금융 조합원 예탁금 등 요건 충족 시 적용되며, 비과세는 ISA·비과세종합저축 등 상품 요건에 따라 달라집니다.</p>
    </div>
"""

_DEPOSIT_EXTRA = """
<section class="block" aria-labelledby="deposit-guide-heading">
  <div class="block-head"><h2 id="deposit-guide-heading">예적금 이자 계산 기준</h2></div>
  <p>입력한 원금(또는 월 납입액)·기간·연이율·과세유형으로 만기 때 받는 세후 이자와 원리합계를 계산합니다. 입력값은 서버로 전송·저장되지 않고 브라우저에서만 계산됩니다.</p>
  <ul>
    <li><strong>목돈 예금</strong>: 원금 × 연이율 × (개월 수 ÷ 12) 단리, 만기 일시지급 기준입니다.</li>
    <li><strong>적금</strong>: 매월 초에 같은 금액을 납입하는 단리 기준으로, 첫 회차가 전체 기간만큼 이자가 붙는다고 보고 계산합니다(월 납입액 × 연이율 ÷ 12 × 개월×(개월+1)÷2).</li>
    <li><strong>세금</strong>: 일반과세 15.4%(소득세 14% + 지방소득세 1.4%), 비과세 0%, 세금우대 9.9%(소득세 9% + 지방소득세 0.9%)를 적용합니다. 세금은 원 단위 미만을 버림(절사)합니다. 세금우대 9.9%는 상호금융 조합원 예탁금 등 현행 실무 기준이며, 상품 요건과 금융회사 안내에 따라 달라질 수 있습니다. 금융회사·상품별 우대금리와 중도해지 이율은 반영하지 않습니다.</li>
    <li><strong>과세 유형 3종 비교</strong>: 결과 카드 아래에 일반과세 15.4%·세금우대 9.9%·비과세 0%를 같은 조건으로 함께 계산한 비교표를 보여 줍니다.</li>
    <li><strong>월평균 세후 이자·실질 연 수익률</strong>: 세후 이자를 개월 수로 나눈 월평균(원 미만 절사)과, 세후 이자를 평균 예치 잔액(목돈 예금은 원금, 적금은 월 납입액 × (개월+1) ÷ 2)과 기간(연 환산)으로 나눈 단순 수익률을 함께 표시합니다.</li>
    <li><strong>근사치 안내</strong>: 적금 이자는 실제 은행이 납입일(영업일 수)을 기준으로 일 단위 이자를 계산하는 방식과 다를 수 있는 근사값입니다. 월 납입일 사이의 일수 차이, 영업일 보정, 이자 지급 시점은 반영하지 않습니다.</li>
    <li>실제 수령액은 금융회사 약관, 우대조건, 이자 지급 방식(월이자지급식·복리식 등)에 따라 달라질 수 있습니다.</li>
  </ul>
</section>
<section class="block" aria-labelledby="deposit-related-heading">
  <div class="block-head"><h2 id="deposit-related-heading">같이 보면 좋은 정보</h2></div>
  <p><a href="/schedule/">금융·일정</a>에서 예적금·공모주 일정을, <a href="/fortune/saju/">간편 사주·만세력</a>과 <a href="/fortune/daily/">오늘의 운세</a>도 무료로 이용해 보세요.</p>
</section>
"""


def _dream_data():
    data = json.loads((ROOT / "data" / "dream_keywords.json").read_text(encoding="utf-8"))
    return data


def _interpretations() -> dict:
    return json.loads((ROOT / "data" / "fortune_interpretations.json").read_text(encoding="utf-8"))


SAJU_INTERP_KEYS = ("elements", "generates", "controls", "stems", "branches", "zodiacs", "samjae")
DAILY_INTERP_KEYS = (
    "elements", "generates", "controls", "day_stem_actions", "stems", "branches",
    "relations", "daily_levels", "ganji_relations",
)


def get_tool_pages() -> list[dict]:
    dreams = _dream_data()
    interp = _interpretations()
    saju_interp = {k: interp[k] for k in SAJU_INTERP_KEYS}
    daily_interp = {k: interp[k] for k in DAILY_INTERP_KEYS}
    daily_js = _DAILY_JS.replace("__INTERP__", _json_script(daily_interp))
    saju_js = _SAJU_JS.replace("__INTERP__", _json_script(saju_interp))
    options = "".join(f'<option value="{_esc(d["keyword"])}"></option>' for d in dreams)
    dream_js = _DREAM_JS_TEMPLATE.replace("__DREAM_DATA__", _json_script(dreams))
    dream_fields = _DREAM_FIELDS.replace("__DREAM_OPTIONS__", options)

    return [
        {
            "slug": "fortune/daily",
            "url": "/fortune/daily/",
            "title": "오늘의 운세·띠별 일진 운세",
            "desc": "날짜를 고르면 그날의 일진(60갑자)과 12띠별 흐름을 전통 상징으로 풀어 보여 주는 무료 운세 도구입니다. 입력값은 서버로 전송되지 않습니다.",
            "eyebrow": "운세·꿈해몽 도구",
            "section_url": "/fortune/",
            "section_title": "운세·꿈해몽",
            "submit": "운세 보기",
            "reset": "오늘로",
            "result_label": "그날의 일진",
            "result_sub_id": "tool-result-sub",
            "result_sub": "날짜를 선택하고 ‘운세 보기’를 눌러 주세요.",
            "result_extra": '<div id="daily-ganji"></div><div id="daily-rows"></div>',
            "note": "1900-01-01~2050-12-31 범위의 일진을 lunar-python 1.5.0 기준으로 계산했습니다. 운세는 재미·참고용 전통 상징 해석이며 중요한 결정의 근거가 아닙니다.",
            "meta": '<span>기준일 2026.12.24</span><span>계산 기준: 한국천문연구원 음양력 · lunar-python 1.5.0</span><span>공식 출처: <a href="https://www.kasi.re.kr" target="_blank" rel="noopener noreferrer nofollow">한국천문연구원</a></span>',
            "default_result": "壬申일",
            "default_sub": "음력 2026-11-16 · 丙午년(말띠) · 2026.12.24 (기본 날짜 기준)",
            "fields": _DAILY_FIELDS,
            "extra": _DAILY_EXTRA + "\n<script>\n" + daily_js + "\n</script>",
            "lastmod": TODAY,
            "jsonld_type": "WebApplication",
        },
        {
            "slug": "fortune/saju",
            "url": "/fortune/saju/",
            "title": "간편 사주·만세력·삼재 조회",
            "desc": "양력·음력 생년월일시로 사주 네 기둥과 띠, 삼재를 계산하는 무료 도구입니다. 1900~2050년 범위를 지키며 입력값은 서버로 전송되지 않습니다.",
            "eyebrow": "운세·꿈해몽 도구",
            "section_url": "/fortune/",
            "section_title": "운세·꿈해몽",
            "submit": "사주 보기",
            "reset": "초기화",
            "result_label": "사주 네 기둥",
            "result_sub": "년주 · 월주 · 일주 · 시주",
            "result_extra": '<div id="saju-rows"></div><div id="saju-detail"></div>',
            "note": "1900~2050년 범위만 지원합니다. 양력·음력 변환과 절기 기준 연주·월주는 lunar-python 1.5.0 기준표를 사용하며, 결과는 재미·참고용입니다. 23시(자시) 일주 전환은 자정 기준(조자시설)입니다.",
            "meta": '<span>기준일 2026.12.24</span><span>계산 기준: 한국천문연구원 음양력 · lunar-python 1.5.0 (사주 sect=2)</span><span>공식 출처: <a href="https://www.kasi.re.kr" target="_blank" rel="noopener noreferrer nofollow">한국천문연구원</a></span>',
            "default_result": "壬申 己酉 丙申 甲午",
            "default_sub": "예시 1992-09-17 12:00 기준 · 생년월일을 바꾸면 바로 다시 계산합니다",
            "fields": _SAJU_FIELDS,
            "extra": _SAJU_EXTRA + "\n<script>\n" + saju_js + "\n</script>",
            "lastmod": TODAY,
            "jsonld_type": "WebApplication",
        },
        {
            "slug": "fortune/dream",
            "url": "/fortune/dream/",
            "title": "꿈해몽 검색기 — 보편 꿈 상징 24종",
            "desc": "돼지·뱀·이·물 등 보편 꿈 상징 24종을 카테고리와 키워드로 실시간 검색하는 무료 꿈해몽 도구입니다. 검색어는 서버로 전송되지 않습니다.",
            "eyebrow": "운세·꿈해몽 도구",
            "section_url": "/fortune/",
            "section_title": "운세·꿈해몽",
            "submit": "검색하기",
            "reset": "초기화",
            "result_label": "검색 결과",
            "result_sub": "카테고리와 키워드로 꿈 상징을 찾아보세요.",
            "result_extra": "",
            "note": "보편 상징 24종을 생활콕이 직접 정리한 참고용 데이터입니다. 꿈해몽은 재미와 참고를 위한 상징 해석이며 중요한 판단의 근거가 아닙니다.",
            "meta": '<span>기준일 2026.12.24</span><span>출처: 생활콕 편집팀 직접 정리(보편 상징 24종)</span>',
            "default_result": "24개 상징",
            "default_sub": "전체 꿈 상징을 모두 보여 줍니다.",
            "fields": dream_fields,
            "extra": _DREAM_EXTRA + "\n<script>\n" + dream_js + "\n</script>",
            "lastmod": TODAY,
            "jsonld_type": "WebApplication",
        },
        {
            "slug": "tools/deposit-calc",
            "url": "/tools/deposit-calc/",
            "title": "예적금 이자 계산기 — 세후 이자·만기 수령액",
            "desc": "원금 또는 월 납입액, 기간, 연이율, 과세유형(일반과세 15.4%·비과세·세금우대)을 입력해 세후 이자와 만기 수령액을 계산합니다.",
            "eyebrow": "무료 도구",
            "section_url": "/tools/",
            "section_title": "무료 도구",
            "submit": "계산하기",
            "reset": "초기화",
            "result_label": "세후 만기 수령액",
            "result_sub": "2026년 기준 세율 · 참고용",
            "result_extra": '<div id="deposit-rows"></div><div id="deposit-compare"></div>',
            "note": "단리·만기 일시지급 기준의 참고용 계산입니다. 세금은 원 단위 미만을 버림(절사)합니다. 실제 지급액은 금융회사 약관·우대금리·납입일자별 이자 계산 방식에 따라 달라질 수 있습니다. 입력값은 서버로 전송·저장되지 않습니다.",
            "meta": '<span>기준일 2026.12.24</span><span>공식 출처: <a href="https://finlife.fss.or.kr/" target="_blank" rel="noopener noreferrer nofollow">금융감독원 금융상품한눈에</a> · <a href="https://www.nts.go.kr/" target="_blank" rel="noopener noreferrer nofollow">국세청</a></span>',
            "default_result": "10,296,100원",
            "default_sub": "목돈 예금 · 단리 · 12개월 · 연 3.5% · 일반과세 15.4% · 세금 원 미만 절사 (기본값)",
            "fields": _DEPOSIT_FIELDS,
            "extra": _DEPOSIT_EXTRA + "\n<script>\n" + _DEPOSIT_JS + "\n</script>",
            "lastmod": TODAY,
            "jsonld_type": "WebApplication",
        },
    ]
