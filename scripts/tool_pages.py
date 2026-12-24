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

# ---------------------------------------------------------------------------
# 5) 퇴직금 계산기
# ---------------------------------------------------------------------------
_CALC_COMMON_JS = r"""
function won(n) { return Math.round(n).toLocaleString('ko-KR') + '원'; }
function numVal(id) {
  const raw = (document.getElementById(id).value || '').trim().replace(/,/g, '');
  if (raw === '') return NaN;
  if (!/^\d+(\.\d+)?$/.test(raw)) return NaN;
  return Number(raw);
}
function addRowTo(box, label, value) {
  const row = document.createElement('div');
  row.className = 'result-row';
  const l = document.createElement('span'); l.className = 'result-row-label'; l.textContent = label;
  const v = document.createElement('span'); v.className = 'result-row-value'; v.textContent = value;
  row.appendChild(l); row.appendChild(v);
  box.appendChild(row);
}
"""

_SEVERANCE_JS = _COMMON_JS + _CALC_COMMON_JS + r"""
const form = document.getElementById('tool-form');
const resultCard = document.getElementById('tool-result');
const resultValue = document.getElementById('tool-result-value');
const resultSub = document.getElementById('tool-result-sub');
const rowsBox = document.getElementById('severance-rows');
const summaryBox = document.getElementById('tool-summary');
const DEFAULT_SUMMARY = summaryBox
  ? { value: document.getElementById('tool-summary-value').textContent, sub: document.getElementById('tool-summary-sub').textContent }
  : null;
function addRow(label, value) { addRowTo(rowsBox, label, value); }
function parseYmd(v) {
  const m = /^(\d{4})-(\d{2})-(\d{2})$/.exec((v || '').trim());
  if (!m) return null;
  const y = Number(m[1]), mo = Number(m[2]), da = Number(m[3]);
  const ms = Date.UTC(y, mo - 1, da);
  const d = new Date(ms);
  if (d.getUTCFullYear() !== y || d.getUTCMonth() !== mo - 1 || d.getUTCDate() !== da) return null;
  return { y: y, m: mo, d: da, ms: ms };
}
function threeMonthStart(y, mo, da) {
  let ny = y, nm = mo - 3;
  if (nm <= 0) { nm += 12; ny -= 1; }
  const last = new Date(Date.UTC(ny, nm, 0)).getUTCDate();
  return Date.UTC(ny, nm - 1, Math.min(da, last));
}
form.addEventListener('input', function (e) {
  if (e.target.id === 'three-month-pay' || e.target.id === 'annual-bonus' || e.target.id === 'annual-leave-pay' || e.target.id === 'daily-ordinary') {
    setFieldError(e.target.id, false);
  }
});
form.addEventListener('change', function (e) {
  if (e.target.id === 'join-date' || e.target.id === 'leave-date') setFieldError(e.target.id, false);
});
form.addEventListener('submit', function (e) {
  e.preventDefault();
  let ok = true;
  const join = parseYmd(document.getElementById('join-date').value);
  if (!join || join.y < 1990 || join.y > 2050) ok = setFieldError('join-date', true, '1990~2050년 사이의 입사일을 입력해 주세요.') && ok;
  else setFieldError('join-date', false);
  const leave = parseYmd(document.getElementById('leave-date').value);
  if (!leave || leave.y < 1990 || leave.y > 2050) ok = setFieldError('leave-date', true, '1990~2050년 사이의 퇴직일을 입력해 주세요.') && ok;
  else setFieldError('leave-date', false);
  if (join && leave && leave.ms <= join.ms) {
    ok = setFieldError('leave-date', true, '퇴직일은 입사일보다 뒤여야 합니다.') && ok;
  }
  const pay = numVal('three-month-pay');
  if (!Number.isFinite(pay) || pay <= 0 || pay > 10000000000) ok = setFieldError('three-month-pay', true, '0보다 크고 100억 원 이하인 금액을 입력해 주세요.') && ok;
  else setFieldError('three-month-pay', false);
  const bonus = numVal('annual-bonus');
  if (!Number.isFinite(bonus) || bonus < 0 || bonus > 10000000000) ok = setFieldError('annual-bonus', true, '0~100억 원 사이의 금액을 입력해 주세요. (없으면 0)') && ok;
  else setFieldError('annual-bonus', false);
  const leavePay = numVal('annual-leave-pay');
  if (!Number.isFinite(leavePay) || leavePay < 0 || leavePay > 10000000000) ok = setFieldError('annual-leave-pay', true, '0~100억 원 사이의 금액을 입력해 주세요. (없으면 0)') && ok;
  else setFieldError('annual-leave-pay', false);
  const rawOrd = (document.getElementById('daily-ordinary').value || '').trim().replace(/,/g, '');
  let ordinary = 0;
  if (rawOrd !== '') {
    ordinary = /^\d+(\.\d+)?$/.test(rawOrd) ? Number(rawOrd) : NaN;
    if (!Number.isFinite(ordinary) || ordinary <= 0 || ordinary > 100000000) ok = setFieldError('daily-ordinary', true, '1원 이상 1억 원 이하로 입력하거나, 모르면 비워 두세요.') && ok;
    else setFieldError('daily-ordinary', false);
  } else setFieldError('daily-ordinary', false);
  if (!ok) { resultCard.hidden = true; return; }
  const days = Math.round((leave.ms - join.ms) / 86400000);
  rowsBox.textContent = '';
  if (days < 365) {
    resultValue.textContent = won(0);
    resultSub.textContent = '계속근로기간 ' + days.toLocaleString('ko-KR') + '일(1년 미만) — 법정 퇴직금 지급 대상이 아닙니다.';
    setSummary(resultValue.textContent, resultSub.textContent);
    addRow('재직일수', days.toLocaleString('ko-KR') + '일 (1년 미만)');
    addRow('법정 퇴직금', '0원 (계속근로 1년 미만)');
    resultCard.hidden = false;
    return;
  }
  const startMs = threeMonthStart(leave.y, leave.m, leave.d);
  const periodDays = Math.round((leave.ms - startMs) / 86400000);
  const bonusAdd = bonus * 3 / 12;
  const leaveAdd = leavePay * 3 / 12;
  const wageTotal = pay + bonusAdd + leaveAdd;
  const avgDaily = wageTotal / periodDays;
  const applied = ordinary > avgDaily ? ordinary : avgDaily;
  const severance = applied * 30 * (days / 365);
  addRow('재직일수', days.toLocaleString('ko-KR') + '일 (약 ' + (days / 365).toFixed(1) + '년)');
  addRow('평균임금 산정 3개월 일수', periodDays.toLocaleString('ko-KR') + '일');
  addRow('퇴직 전 3개월 임금총액', won(pay));
  addRow('상여금 가산액 (×3/12)', '+' + won(bonusAdd));
  addRow('연차수당 가산액 (×3/12)', '+' + won(leaveAdd));
  addRow('평균임금 산정 임금총액', won(wageTotal));
  addRow('1일 평균임금', won(avgDaily));
  addRow('1일 통상임금', ordinary > 0 ? won(ordinary) : '미입력 (평균임금 적용)');
  addRow('적용 1일 임금', won(applied) + (ordinary > avgDaily ? ' (통상임금 적용)' : ' (평균임금 적용)'));
  resultValue.textContent = won(severance);
  resultSub.textContent = '세전 기준 · ' + days.toLocaleString('ko-KR') + '일 재직 · 1일 평균임금 ' + won(avgDaily) + ' × 30일 × (' + days.toLocaleString('ko-KR') + '일 ÷ 365)';
  setSummary(resultValue.textContent, resultSub.textContent);
  resultCard.hidden = false;
});
form.addEventListener('reset', function () {
  setTimeout(function () {
    ['join-date','leave-date','three-month-pay','annual-bonus','annual-leave-pay','daily-ordinary'].forEach(function (id) { setFieldError(id, false); });
    resultCard.hidden = true;
    rowsBox.textContent = '';
    if (DEFAULT_SUMMARY) setSummary(DEFAULT_SUMMARY.value, DEFAULT_SUMMARY.sub);
  }, 0);
});
"""

_SEVERANCE_FIELDS = """
    <div class="field">
      <label for="join-date">입사일</label>
      <input class="input" id="join-date" name="join-date" type="date" autocomplete="off" min="1990-01-01" max="2050-12-31" value="2020-01-01" aria-describedby="join-date-hint join-date-error" aria-invalid="false" required>
      <p class="hint" id="join-date-hint">근로계약을 시작한 날(입사일)입니다. 1990~2050년.</p>
      <p class="error" id="join-date-error" hidden>1990~2050년 사이의 입사일을 입력해 주세요.</p>
    </div>
    <div class="field">
      <label for="leave-date">퇴직일</label>
      <input class="input" id="leave-date" name="leave-date" type="date" autocomplete="off" min="1990-01-01" max="2050-12-31" value="2027-01-01" aria-describedby="leave-date-hint leave-date-error" aria-invalid="false" required>
      <p class="hint" id="leave-date-hint">마지막으로 근무한 날의 다음 날을 입력하세요. (고용노동부 퇴직금 계산기 기준)</p>
      <p class="error" id="leave-date-error" hidden>1990~2050년 사이의 퇴직일을 입력해 주세요.</p>
    </div>
    <div class="field">
      <label for="three-month-pay">퇴직 전 3개월 임금 총액(세전)</label>
      <input class="input" id="three-month-pay" name="three-month-pay" type="number" inputmode="numeric" autocomplete="off" min="1" max="10000000000" step="10000" value="9000000" placeholder="예: 9000000" aria-describedby="three-month-pay-hint three-month-pay-error" aria-invalid="false">
      <p class="hint" id="three-month-pay-hint">기본급·각종 수당 등 퇴직 전 3개월 동안 지급된 임금 총액(세전)입니다. 최대 100억 원.</p>
      <p class="error" id="three-month-pay-error" hidden>0보다 크고 100억 원 이하인 금액을 입력해 주세요.</p>
    </div>
    <div class="field">
      <label for="annual-bonus">최근 1년간 상여금 총액 (없으면 0)</label>
      <input class="input" id="annual-bonus" name="annual-bonus" type="number" inputmode="numeric" autocomplete="off" min="0" max="10000000000" step="10000" value="4000000" placeholder="예: 4000000" aria-describedby="annual-bonus-hint annual-bonus-error" aria-invalid="false">
      <p class="hint" id="annual-bonus-hint">퇴직일 이전 12개월 동안 지급받은 정기상여금 전액. 3개월분(×3/12)을 평균임금에 더합니다.</p>
      <p class="error" id="annual-bonus-error" hidden>0~100억 원 사이의 금액을 입력해 주세요.</p>
    </div>
    <div class="field">
      <label for="annual-leave-pay">최근 1년간 연차수당 총액 (없으면 0)</label>
      <input class="input" id="annual-leave-pay" name="annual-leave-pay" type="number" inputmode="numeric" autocomplete="off" min="0" max="10000000000" step="10000" value="1200000" placeholder="예: 1200000" aria-describedby="annual-leave-pay-hint annual-leave-pay-error" aria-invalid="false">
      <p class="hint" id="annual-leave-pay-hint">퇴직 전 1년 사이 발생한 미사용 연차휴가 수당 총액. 3개월분(×3/12)을 평균임금에 더합니다.</p>
      <p class="error" id="annual-leave-pay-error" hidden>0~100억 원 사이의 금액을 입력해 주세요.</p>
    </div>
    <div class="field">
      <label for="daily-ordinary">1일 통상임금 (모르면 비움)</label>
      <input class="input" id="daily-ordinary" name="daily-ordinary" type="number" inputmode="numeric" autocomplete="off" min="1" max="100000000" step="100" value="" placeholder="예: 120000" aria-describedby="daily-ordinary-hint daily-ordinary-error" aria-invalid="false">
      <p class="hint" id="daily-ordinary-hint">1일 통상임금이 1일 평균임금보다 크면 통상임금으로 계산합니다. 모르면 비워 두세요.</p>
      <p class="error" id="daily-ordinary-error" hidden>1원 이상 1억 원 이하로 입력하거나, 모르면 비워 두세요.</p>
    </div>
"""

_SEVERANCE_EXTRA = """
<section class="block" aria-labelledby="severance-guide-heading">
  <div class="block-head"><h2 id="severance-guide-heading">퇴직금 계산 기준</h2></div>
  <p>입사일·퇴직일과 임금 자료를 넣으면 고용노동부 방식으로 세전 법정 퇴직금을 계산합니다. 입력값은 서버로 전송·저장되지 않고 브라우저에서만 계산됩니다.</p>
  <ul>
    <li><strong>지급 대상</strong>: 4주간을 평균해 1주 소정근로시간이 15시간 이상이고, 1년 이상 계속근로한 뒤 퇴직한 근로자입니다(근로자퇴직급여 보장법 제4조·제8조).</li>
    <li><strong>평균임금</strong>: 퇴직일 이전 3개월 동안 지급된 임금총액을 그 3개월의 총일수로 나눈 금액입니다(근로기준법 제2조 제1항 제6호).</li>
    <li><strong>상여금·연차수당</strong>: 퇴직일 이전 12개월 동안 지급받은 상여금 전액과 미사용 연차수당은 3개월분(×3/12)을 더해 평균임금에 산입합니다(고용노동부 예규·행정해석).</li>
    <li><strong>퇴직금 공식</strong>: 1일 평균임금 × 30일 × (계속근로일수 ÷ 365). 1일 평균임금이 1일 통상임금보다 적으면 통상임금을 적용합니다(근로기준법 제2조 제2항).</li>
    <li><strong>퇴직일</strong>: 마지막으로 근무한 날의 다음 날 기준이며, 사용자는 지급 사유가 발생한 날부터 14일 이내에 퇴직금을 지급해야 합니다(같은 법 제9조).</li>
    <li><strong>참고</strong>: 육아휴직 등 평균임금 산정에서 제외되는 기간, 회사 내규, 통상임금·수당 산입 범위에 따라 실제 금액은 달라질 수 있습니다. 근무기간 중 퇴직금 중간정산을 받았다면 그 이후 기간만 따로 계산해야 합니다.</li>
  </ul>
</section>
<section class="block" aria-labelledby="severance-related-heading">
  <div class="block-head"><h2 id="severance-related-heading">같이 보면 좋은 정보</h2></div>
  <p><a href="/tools/weekly-allowance/">주휴수당 계산기</a>로 주휴수당을 확인하고, <a href="/tools/2027-minimum-wage/">2027년 최저임금 10,700원 기준</a>과 <a href="/tools/">다른 무료 도구</a>도 함께 보세요.</p>
</section>
"""


# ---------------------------------------------------------------------------
# 6) 주휴수당 계산기
# ---------------------------------------------------------------------------
_WEEKLY_JS = _COMMON_JS + _CALC_COMMON_JS + r"""
const MIN_WAGE_2027 = 10700;
const form = document.getElementById('tool-form');
const resultCard = document.getElementById('tool-result');
const resultValue = document.getElementById('tool-result-value');
const resultSub = document.getElementById('tool-result-sub');
const rowsBox = document.getElementById('weekly-rows');
const summaryBox = document.getElementById('tool-summary');
const DEFAULT_SUMMARY = summaryBox
  ? { value: document.getElementById('tool-summary-value').textContent, sub: document.getElementById('tool-summary-sub').textContent }
  : null;
function addRow(label, value) { addRowTo(rowsBox, label, value); }
function attendance() {
  const c = form.querySelector('input[name="attendance"]:checked');
  return c ? c.value : 'present';
}
form.addEventListener('input', function (e) {
  if (e.target.id === 'wage' || e.target.id === 'hours') setFieldError(e.target.id, false);
});
form.addEventListener('change', function (e) {
  if (e.target.name === 'attendance') { /* 라디오 변경 시 오류 없음 */ }
});
form.addEventListener('submit', function (e) {
  e.preventDefault();
  let ok = true;
  const wage = numVal('wage');
  if (!Number.isFinite(wage) || wage < 1 || wage > 1000000) ok = setFieldError('wage', true, '1원 이상 100만 원 이하의 시급을 입력해 주세요.') && ok;
  else setFieldError('wage', false);
  const hours = numVal('hours');
  if (!Number.isFinite(hours) || hours < 1 || hours > 68) ok = setFieldError('hours', true, '1~68시간 사이의 주 소정근로시간을 입력해 주세요.') && ok;
  else setFieldError('hours', false);
  if (!ok) { resultCard.hidden = true; return; }
  const attended = attendance() === 'present';
  rowsBox.textContent = '';
  let eligible = true, reason = '';
  if (hours < 15) { eligible = false; reason = '4주 평균 1주 소정근로시간 15시간 미만'; }
  else if (!attended) { eligible = false; reason = '소정근로일 결근'; }
  const holidayHours = eligible ? Math.min(8, hours / 40 * 8) : 0;
  const hh = (Math.round(holidayHours * 100) / 100).toLocaleString('ko-KR');
  addRow('1주 소정근로시간', hours.toLocaleString('ko-KR') + '시간');
  addRow('개근 여부', attended ? '소정근로일 모두 출근(개근)' : '결근 있음');
  if (!eligible) {
    addRow('주휴수당', '0원 (' + reason + ')');
    addRow('지급 조건', '4주 평균 1주 소정근로 15시간 이상 + 소정근로일 개근');
    resultValue.textContent = won(0);
    resultSub.textContent = '주휴수당 지급 대상이 아닙니다 — ' + reason + '.';
    setSummary(resultValue.textContent, resultSub.textContent);
    resultCard.hidden = false;
    return;
  }
  const weekly = Math.round(holidayHours * wage);
  const weeklyWork = Math.round(hours * wage);
  const weeklyTotal = weeklyWork + weekly;
  const monthly = Math.round(weekly * 365 / 12 / 7);
  addRow('주휴시간', hh + '시간 (주 소정근로시간 ÷ 5, 최대 8시간)');
  addRow('주휴수당 (주당)', won(weekly));
  addRow('주급 합계 (소정근로 + 주휴)', won(weeklyTotal) + ' (' + won(weeklyWork) + ' + ' + won(weekly) + ')');
  addRow('월 환산 주휴수당 (약 4.345주)', won(monthly));
  if (wage < MIN_WAGE_2027) addRow('2027년 최저임금 확인', '입력 시급 ' + won(wage) + '은 2027년 최저임금 10,700원보다 낮습니다.');
  else addRow('2027년 최저임금 확인', '2027년 최저임금 10,700원 이상');
  resultValue.textContent = won(weekly);
  resultSub.textContent = '주 ' + hours.toLocaleString('ko-KR') + '시간 · 개근 · 시급 ' + won(wage) + ' · 주휴 ' + hh + '시간 · 2027년 최저임금 기준';
  setSummary(resultValue.textContent, resultSub.textContent);
  resultCard.hidden = false;
});
form.addEventListener('reset', function () {
  setTimeout(function () {
    ['wage','hours'].forEach(function (id) { setFieldError(id, false); });
    resultCard.hidden = true;
    rowsBox.textContent = '';
    if (DEFAULT_SUMMARY) setSummary(DEFAULT_SUMMARY.value, DEFAULT_SUMMARY.sub);
  }, 0);
});
"""

_WEEKLY_FIELDS = """
    <div class="field">
      <label for="wage">시급(원)</label>
      <input class="input" id="wage" name="wage" type="number" inputmode="numeric" autocomplete="off" min="1" max="1000000" step="10" value="10700" placeholder="예: 10700" aria-describedby="wage-hint wage-error" aria-invalid="false" required>
      <p class="hint" id="wage-hint">2027년 최저임금 시간급은 10,700원입니다. 입력한 시급이 최저임금 이상인지도 결과에서 확인해 줍니다.</p>
      <p class="error" id="wage-error" hidden>1원 이상 100만 원 이하의 시급을 입력해 주세요.</p>
    </div>
    <div class="field">
      <label for="hours">1주 소정근로시간(시간)</label>
      <input class="input" id="hours" name="hours" type="number" inputmode="decimal" autocomplete="off" min="1" max="68" step="0.5" value="40" placeholder="예: 40" aria-describedby="hours-hint hours-error" aria-invalid="false" required>
      <p class="hint" id="hours-hint">근로계약에서 정한 1주 소정근로시간(휴게시간 제외). 40시간을 넘으면 주휴시간은 최대 8시간입니다.</p>
      <p class="error" id="hours-error" hidden>1~68시간 사이의 주 소정근로시간을 입력해 주세요.</p>
    </div>
    <fieldset class="field">
      <legend class="field-label">소정근로일 개근 여부</legend>
      <label class="check-field" for="attendance-present"><input type="radio" id="attendance-present" name="attendance" value="present" checked> 개근함 (소정근로일 모두 출근)</label>
      <label class="check-field" for="attendance-absent"><input type="radio" id="attendance-absent" name="attendance" value="absent"> 결근이 있었음</label>
    </fieldset>
"""

_WEEKLY_EXTRA = """
<section class="block" aria-labelledby="weekly-guide-heading">
  <div class="block-head"><h2 id="weekly-guide-heading">주휴수당 계산 기준</h2></div>
  <p>시급과 1주 소정근로시간을 넣으면 주휴시간·주당 주휴수당·주급 합계·월 환산 주휴수당을 계산합니다. 입력값은 서버로 전송·저장되지 않고 브라우저에서만 계산됩니다.</p>
  <ul>
    <li><strong>지급 조건</strong>: 4주간을 평균해 1주 소정근로시간이 15시간 이상이고, 1주간의 소정근로일을 개근한 근로자에게 유급 주휴일과 주휴수당이 발생합니다(근로기준법 제55조·같은 법 시행령 제30조).</li>
    <li><strong>주휴시간</strong>: 주 40시간 미만이면 「주 소정근로시간 ÷ 40 × 8시간」, 40시간 이상이면 최대 8시간입니다. (예: 주 20시간 → 4시간)</li>
    <li><strong>주휴수당</strong>: 주휴시간 × 시급. 2027년 최저임금(시간급 10,700원)을 기본값으로 두고, 최저임금 미만 시급은 결과에서 경고합니다.</li>
    <li><strong>월 환산</strong>: 주당 주휴수당 × 365 ÷ 12 ÷ 7(약 4.345주)로 계산한 참고값입니다.</li>
    <li><strong>적용 범위</strong>: 주휴 규정은 5인 미만 사업장에도 적용됩니다. 다만 근무일·근무시간이 일정하지 않은 형태에서는 실제 주휴수당이 달라질 수 있습니다.</li>
    <li><strong>참고</strong>: 지각·조퇴·휴가는 결근으로 보지 않습니다. 최종 지급액은 근로계약서와 급여 명세서, 고용노동부 상담(1350)으로 확인해 보시기 바랍니다.</li>
  </ul>
</section>
<section class="block" aria-labelledby="weekly-related-heading">
  <div class="block-head"><h2 id="weekly-related-heading">같이 보면 좋은 정보</h2></div>
  <p><a href="/tools/2027-minimum-wage/">2027년 최저임금 10,700원 확정</a> 글에서 월 환산 2,236,300원 계산 기준을 확인하고, <a href="/tools/severance-calc/">퇴직금 계산기</a>와 <a href="/tools/">다른 무료 도구</a>도 써 보세요.</p>
</section>
"""


# ---------------------------------------------------------------------------
# 7) 부동산 중개보수 계산기
# ---------------------------------------------------------------------------
_BROKER_JS = _COMMON_JS + _CALC_COMMON_JS + r"""
const SALE_RATES = [
  { max: 50000000, rate: 0.6, cap: 250000, label: '5천만 원 미만' },
  { max: 200000000, rate: 0.5, cap: 800000, label: '5천만 원 이상 2억 원 미만' },
  { max: 900000000, rate: 0.4, cap: null, label: '2억 원 이상 9억 원 미만' },
  { max: 1200000000, rate: 0.5, cap: null, label: '9억 원 이상 12억 원 미만' },
  { max: 1500000000, rate: 0.6, cap: null, label: '12억 원 이상 15억 원 미만' },
  { max: Infinity, rate: 0.7, cap: null, label: '15억 원 이상' }
];
const LEASE_RATES = [
  { max: 50000000, rate: 0.5, cap: 200000, label: '5천만 원 미만' },
  { max: 100000000, rate: 0.4, cap: 300000, label: '5천만 원 이상 1억 원 미만' },
  { max: 600000000, rate: 0.3, cap: null, label: '1억 원 이상 6억 원 미만' },
  { max: 1200000000, rate: 0.4, cap: null, label: '6억 원 이상 12억 원 미만' },
  { max: 1500000000, rate: 0.5, cap: null, label: '12억 원 이상 15억 원 미만' },
  { max: Infinity, rate: 0.6, cap: null, label: '15억 원 이상' }
];
const DEAL_NAMES = { sale: '매매·교환', lease: '임대차(전세)', monthly: '임대차(월세)' };
const form = document.getElementById('tool-form');
const resultCard = document.getElementById('tool-result');
const resultValue = document.getElementById('tool-result-value');
const resultSub = document.getElementById('tool-result-sub');
const rowsBox = document.getElementById('broker-rows');
const summaryBox = document.getElementById('tool-summary');
const DEFAULT_SUMMARY = summaryBox
  ? { value: document.getElementById('tool-summary-value').textContent, sub: document.getElementById('tool-summary-sub').textContent }
  : null;
function addRow(label, value) { addRowTo(rowsBox, label, value); }
function dealType() {
  const c = form.querySelector('input[name="deal"]:checked');
  return c ? c.value : 'sale';
}
function syncDeal() {
  const d = dealType();
  document.getElementById('deal-amount-field').hidden = d === 'monthly';
  document.getElementById('monthly-fields').hidden = d !== 'monthly';
}
function bracketOf(amount, table) {
  for (let i = 0; i < table.length; i++) {
    if (amount < table[i].max) return table[i];
  }
  return table[table.length - 1];
}
form.addEventListener('change', function (e) {
  if (e.target.name === 'deal') {
    syncDeal();
    ['deal-amount', 'deposit', 'rent'].forEach(function (id) { setFieldError(id, false); });
  }
});
form.addEventListener('input', function (e) {
  if (e.target.id === 'deal-amount' || e.target.id === 'deposit' || e.target.id === 'rent') setFieldError(e.target.id, false);
});
form.addEventListener('submit', function (e) {
  e.preventDefault();
  const d = dealType();
  let ok = true;
  let amount = 0, amountNote = '';
  if (d === 'monthly') {
    const dep = numVal('deposit');
    const rent = numVal('rent');
    if (!Number.isFinite(dep) || dep < 0 || dep > 1000000000000) ok = setFieldError('deposit', true, '0~1조 원 사이의 보증금을 입력해 주세요.') && ok;
    else setFieldError('deposit', false);
    if (!Number.isFinite(rent) || rent <= 0 || rent > 1000000000) ok = setFieldError('rent', true, '0보다 크고 10억 원 이하의 월세를 입력해 주세요.') && ok;
    else setFieldError('rent', false);
    if (!ok) { resultCard.hidden = true; return; }
    amount = dep + rent * 100;
    amountNote = '보증금 ' + won(dep) + ' + 월세 ' + won(rent) + ' × 100';
    if (amount < 50000000) {
      amount = dep + rent * 70;
      amountNote = '보증금 ' + won(dep) + ' + 월세 ' + won(rent) + ' × 70 (5천만 원 미만 재산정)';
    }
    setFieldError('deal-amount', false);
  } else {
    const raw = numVal('deal-amount');
    if (!Number.isFinite(raw) || raw <= 0 || raw > 1000000000000) ok = setFieldError('deal-amount', true, '0보다 크고 1조 원 이하의 거래금액을 입력해 주세요.') && ok;
    else setFieldError('deal-amount', false);
    setFieldError('deposit', false); setFieldError('rent', false);
    if (!ok) { resultCard.hidden = true; return; }
    amount = raw;
  }
  const table = d === 'sale' ? SALE_RATES : LEASE_RATES;
  const br = bracketOf(amount, table);
  let fee = Math.round(amount * br.rate / 100);
  let capped = false;
  if (br.cap != null && fee > br.cap) { fee = br.cap; capped = true; }
  const vat = Math.round(fee * 0.1);
  const total = fee + vat;
  rowsBox.textContent = '';
  addRow('거래 유형', DEAL_NAMES[d]);
  addRow('중개보수 산정 거래금액', won(amount) + (d === 'monthly' ? ' (' + amountNote + ')' : ''));
  addRow('적용 구간·상한요율', br.label + ' · ' + br.rate + '%');
  addRow('한도액', br.cap != null ? won(br.cap) + (capped ? ' (한도액 적용)' : ' (한도액 미적용)') : '해당 없음');
  addRow('중개보수 상한 (공급가액)', won(fee));
  addRow('부가가치세 (10%)', won(vat));
  addRow('합계 (부가가치세 포함)', won(total));
  resultValue.textContent = won(total);
  resultSub.textContent = DEAL_NAMES[d] + ' · 거래금액 ' + won(amount) + ' · 상한요율 ' + br.rate + '%' + (capped ? ' · 한도액 적용' : '') + ' · 부가가치세 별도';
  setSummary(resultValue.textContent, resultSub.textContent);
  resultCard.hidden = false;
});
form.addEventListener('reset', function () {
  setTimeout(function () {
    ['deal-amount','deposit','rent'].forEach(function (id) { setFieldError(id, false); });
    resultCard.hidden = true;
    rowsBox.textContent = '';
    syncDeal();
    if (DEFAULT_SUMMARY) setSummary(DEFAULT_SUMMARY.value, DEFAULT_SUMMARY.sub);
  }, 0);
});
syncDeal();
"""

_BROKER_FIELDS = """
    <fieldset class="field">
      <legend class="field-label">거래 유형</legend>
      <label class="check-field" for="deal-sale"><input type="radio" id="deal-sale" name="deal" value="sale" checked> 주택 매매·교환</label>
      <label class="check-field" for="deal-lease"><input type="radio" id="deal-lease" name="deal" value="lease"> 주택 임대차 (전세)</label>
      <label class="check-field" for="deal-monthly"><input type="radio" id="deal-monthly" name="deal" value="monthly"> 주택 임대차 (월세)</label>
    </fieldset>
    <div class="field" id="deal-amount-field">
      <label for="deal-amount">거래금액(매매가 또는 전세보증금, 원)</label>
      <input class="input" id="deal-amount" name="deal-amount" type="number" inputmode="numeric" autocomplete="off" min="1" max="1000000000000" step="1000000" value="800000000" placeholder="예: 800000000" aria-describedby="deal-amount-hint deal-amount-error" aria-invalid="false">
      <p class="hint" id="deal-amount-hint">매매가 또는 전세보증금을 원 단위로 입력하세요. 최대 1조 원</p>
      <p class="error" id="deal-amount-error" hidden>0보다 크고 1조 원 이하의 거래금액을 입력해 주세요.</p>
    </div>
    <div id="monthly-fields" hidden>
      <div class="field">
        <label for="deposit">보증금(원)</label>
        <input class="input" id="deposit" name="deposit" type="number" inputmode="numeric" autocomplete="off" min="0" max="1000000000000" step="1000000" value="100000000" placeholder="예: 100000000" aria-describedby="deposit-hint deposit-error" aria-invalid="false">
        <p class="hint" id="deposit-hint">월세 계약의 보증금입니다. 보증금이 없으면 0을 입력하세요.</p>
        <p class="error" id="deposit-error" hidden>0~1조 원 사이의 보증금을 입력해 주세요.</p>
      </div>
      <div class="field">
        <label for="rent">월세(원)</label>
        <input class="input" id="rent" name="rent" type="number" inputmode="numeric" autocomplete="off" min="1" max="1000000000" step="10000" value="500000" placeholder="예: 500000" aria-describedby="rent-hint rent-error" aria-invalid="false">
        <p class="hint" id="rent-hint">월 단위 차임(월세)입니다. 거래금액은 보증금 + (월세 × 100), 5천만 원 미만이면 보증금 + (월세 × 70)으로 계산합니다.</p>
        <p class="error" id="rent-error" hidden>0보다 크고 10억 원 이하의 월세를 입력해 주세요.</p>
      </div>
    </div>
"""

_BROKER_RATE_ROWS = [
    ("매매·교환", [
        ("5천만 원 미만", "0.6% (한도 25만 원)"),
        ("5천만 원 이상 2억 원 미만", "0.5% (한도 80만 원)"),
        ("2억 원 이상 9억 원 미만", "0.4%"),
        ("9억 원 이상 12억 원 미만", "0.5%"),
        ("12억 원 이상 15억 원 미만", "0.6%"),
        ("15억 원 이상", "0.7%"),
    ]),
    ("임대차 등", [
        ("5천만 원 미만", "0.5% (한도 20만 원)"),
        ("5천만 원 이상 1억 원 미만", "0.4% (한도 30만 원)"),
        ("1억 원 이상 6억 원 미만", "0.3%"),
        ("6억 원 이상 12억 원 미만", "0.4%"),
        ("12억 원 이상 15억 원 미만", "0.5%"),
        ("15억 원 이상", "0.6%"),
    ]),
]


def _broker_rate_table() -> str:
    blocks = []
    for deal, rows in _BROKER_RATE_ROWS:
        items = "".join(
            f'<li><strong>{_esc(limit)}</strong>: {_esc(rate)}</li>' for limit, rate in rows
        )
        blocks.append(
            '<div class="detail-block">'
            f'<h3 class="detail-title">주택 {_esc(deal)} 상한요율</h3>'
            f'<ul>{items}</ul></div>'
        )
    return "".join(blocks)


def _broker_extra() -> str:
    return """
<section class="block" aria-labelledby="broker-guide-heading">
  <div class="block-head"><h2 id="broker-guide-heading">부동산 중개보수 계산 기준</h2></div>
  <p>주택 중개보수 상한요율표(공인중개사법 시행규칙 제20조·별표 1, 2021년 10월 19일 시행)로 중개보수 상한액과 부가가치세를 계산합니다. 입력값은 서버로 전송·저장되지 않고 브라우저에서만 계산됩니다.</p>
  __RATE_TABLE__
  <ul>
    <li><strong>상한요율 이내에서 협의</strong>: 중개보수는 위 상한요율·한도액을 넘지 않는 범위에서 의뢰인과 공인중개사가 협의해 정합니다.</li>
    <li><strong>한도액</strong>: 거래금액 × 상한요율이 한도액을 넘으면 한도액이 상한이 됩니다. (예: 매매 4,900만 원 → 0.6%는 294,000원이지만 한도액 25만 원)</li>
    <li><strong>임대차 거래금액</strong>: 보증금이 있는 경우 「보증금 + (월 단위 차임 × 100)」, 이렇게 계산한 거래금액이 5천만 원 미만이면 「보증금 + (월 단위 차임 × 70)」으로 다시 산정합니다(같은 규칙 제20조 제5항).</li>
    <li><strong>부가가치세</strong>: 중개보수에 대한 부가가치세는 별도입니다(과세사업자 기준 10%).</li>
    <li><strong>주택 외</strong>: 상가·토지 등 주택 외 중개대상물은 거래금액의 0.9% 이내에서 협의로 정합니다. 오피스텔은 전용면적 85㎡ 이하 등 요건에 따라 별표 2의 요율(매매·교환 0.5%, 임대차 0.4%)이 적용됩니다.</li>
    <li><strong>참고</strong>: 지자체 조례·개업공인중개사 안내에 따라 달라질 수 있으며, 실제 금액은 중개계약서와 요율표로 확인해 보시기 바랍니다.</li>
  </ul>
</section>
<section class="block" aria-labelledby="broker-related-heading">
  <div class="block-head"><h2 id="broker-related-heading">같이 보면 좋은 정보</h2></div>
  <p><a href="/tools/deposit-calc/">예적금 이자 계산기</a>와 <a href="/tools/severance-calc/">퇴직금 계산기</a>, <a href="/tools/">다른 무료 도구</a>도 함께 확인해 보세요.</p>
</section>
""".replace("__RATE_TABLE__", _broker_rate_table())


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
        {
            "slug": "tools/severance-calc",
            "url": "/tools/severance-calc/",
            "title": "퇴직금 계산기 — 평균임금·상여금·연차수당 반영",
            "desc": "입사일·퇴직일과 최근 3개월 임금총액, 상여금, 연차수당, 통상임금을 넣어 고용노동부 방식으로 세전 법정 퇴직금을 계산합니다.",
            "eyebrow": "무료 도구",
            "section_url": "/tools/",
            "section_title": "무료 도구",
            "submit": "퇴직금 계산하기",
            "reset": "초기화",
            "result_label": "예상 퇴직금 (세전)",
            "result_sub": "세전 기준 · 퇴직금 = 1일 평균임금 × 30일 × (계속근로일수 ÷ 365)",
            "result_extra": '<div id="severance-rows"></div>',
            "note": "고용노동부 퇴직금 계산 방식(평균임금 × 30일 × 계속근로일수 ÷ 365)을 따른 참고용 계산입니다. 실제 퇴직금은 회사 내규, 평균임금 산정 제외 기간(육아휴직 등), 수당 산입 범위에 따라 달라질 수 있습니다. 입력값은 서버로 전송·저장되지 않습니다.",
            "meta": '<span>기준일 2026.12.25</span><span>계산 기준: 근로기준법 제2조 · 근로자퇴직급여 보장법 제8조</span><span>공식 출처: <a href="https://www.moel.go.kr/retirementpayCal.do" target="_blank" rel="noopener noreferrer nofollow">고용노동부 퇴직금 계산기</a></span>',
            "default_result": "23,529,273원",
            "default_sub": "세전 기준 · 2,557일 재직 · 기본값 2020-01-01 ~ 2027-01-01 · 3개월 임금 9,000,000원",
            "fields": _SEVERANCE_FIELDS,
            "extra": _SEVERANCE_EXTRA + "\n<script>\n" + _SEVERANCE_JS + "\n</script>",
            "lastmod": "2026-12-25",
            "jsonld_type": "WebApplication",
        },
        {
            "slug": "tools/weekly-allowance",
            "url": "/tools/weekly-allowance/",
            "title": "주휴수당 계산기 — 2027년 최저임금 10,700원 기준",
            "desc": "시급과 1주 소정근로시간, 개근 여부를 넣어 주휴시간·주당 주휴수당·주급 합계·월 환산 주휴수당을 계산합니다. 2027년 최저임금 10,700원 기준.",
            "eyebrow": "무료 도구",
            "section_url": "/tools/",
            "section_title": "무료 도구",
            "submit": "주휴수당 계산하기",
            "reset": "초기화",
            "result_label": "주휴수당 (주당)",
            "result_sub": "2027년 최저임금 10,700원 · 주 40시간 · 개근 기준",
            "result_extra": '<div id="weekly-rows"></div>',
            "note": "주휴수당은 4주 평균 1주 소정근로시간이 15시간 이상이고 소정근로일을 개근한 근로자에게 지급됩니다(근로기준법 제55조·시행령 제30조). 근무 형태에 따라 실제 주휴수당은 달라질 수 있습니다. 입력값은 서버로 전송·저장되지 않습니다.",
            "meta": '<span>기준일 2026.12.25</span><span>계산 기준: 2027년 최저임금 시간급 10,700원 · 근로기준법 제55조</span><span>공식 출처: <a href="https://www.law.go.kr/admRulInfoP.do?admRulSeq=2100000283564" target="_blank" rel="noopener noreferrer nofollow">고용노동부 최저임금 고시</a> · <a href="https://www.moel.go.kr" target="_blank" rel="noopener noreferrer nofollow">고용노동부</a></span>',
            "default_result": "85,600원",
            "default_sub": "2027년 최저임금 10,700원 · 주 40시간 · 개근 기준 · 주휴시간 8시간",
            "fields": _WEEKLY_FIELDS,
            "extra": _WEEKLY_EXTRA + "\n<script>\n" + _WEEKLY_JS + "\n</script>",
            "lastmod": "2026-12-25",
            "jsonld_type": "WebApplication",
        },
        {
            "slug": "tools/broker-fee-calc",
            "url": "/tools/broker-fee-calc/",
            "title": "부동산 중개보수 계산기 — 매매·전세·월세 상한요율",
            "desc": "주택 매매·전세·월세 거래금액을 넣어 공인중개사법 시행규칙상 중개보수 상한액과 부가가치세를 계산합니다.",
            "eyebrow": "무료 도구",
            "section_url": "/tools/",
            "section_title": "무료 도구",
            "submit": "중개보수 계산하기",
            "reset": "초기화",
            "result_label": "중개보수 상한 (부가가치세 포함)",
            "result_sub": "매매·교환 · 거래금액 800,000,000원 · 상한요율 0.4% · 부가가치세 별도",
            "result_extra": '<div id="broker-rows"></div>',
            "note": "공인중개사법 시행규칙 제20조·별표 1(2021.10.19 시행)의 주택 중개보수 상한요율과 한도액을 적용한 참고용 계산입니다. 중개보수는 상한 이내에서 협의로 정하며, 부가가치세는 별도입니다. 입력값은 서버로 전송·저장되지 않습니다.",
            "meta": '<span>기준일 2026.12.25</span><span>계산 기준: 공인중개사법 시행규칙 제20조 · 별표 1 (2021.10.19 시행)</span><span>공식 출처: <a href="https://www.law.go.kr" target="_blank" rel="noopener noreferrer nofollow">법제처 국가법령정보센터</a></span>',
            "default_result": "3,520,000원",
            "default_sub": "매매·교환 · 거래금액 800,000,000원 · 상한요율 0.4% · 부가가치세 별도",
            "fields": _BROKER_FIELDS,
            "extra": _broker_extra() + "\n<script>\n" + _BROKER_JS + "\n</script>",
            "lastmod": "2026-12-25",
            "jsonld_type": "WebApplication",
        },
    ]
