// koktip-tracker — 생활콕(koktip.com) 경량 자체 방문자 트래커 Worker (KV 저장)
// - 개인정보 비저장: IP·쿠키·지문 없음. 경로(pathname)·유입 호스트만 집계.
// - 실시간 접속자 중복 제거용으로만 (일일 랜덤 솔트 + IP + UA)의 단방향 해시를 90초 TTL 키로 쓴다.
// - CORS: koktip.com(www 포함)만 허용.
const ALLOWED_ORIGINS = new Set(["https://koktip.com", "https://www.koktip.com"]);
const KST_OFFSET_MS = 9 * 3600 * 1000;
const LIVE_TTL = 180;
const DAY_TTL = 60 * 24 * 3600;
const MAX_PATH = 200;
const BOT_RE = /bot|crawl|spider|slurp|bingpreview|yandex|baidu|facebookexternalhit|headless|curl\/|wget\//i;
const SKIP_PREFIX = ["/assets/", "/data/"];

function corsHeaders(request) {
  const origin = request.headers.get("origin") || "";
  const h = {
    "Access-Control-Allow-Methods": "GET,POST,OPTIONS",
    "Access-Control-Allow-Headers": "Content-Type",
    "Access-Control-Max-Age": "86400",
    "Vary": "Origin",
  };
  if (ALLOWED_ORIGINS.has(origin)) h["Access-Control-Allow-Origin"] = origin;
  return h;
}

function json(obj, status, extra) {
  return new Response(JSON.stringify(obj), {
    status,
    headers: { "Content-Type": "application/json; charset=utf-8", "Cache-Control": "no-store", ...(extra || {}) },
  });
}

function kstDate(ms) {
  return new Date(ms + KST_OFFSET_MS).toISOString().slice(0, 10);
}

function kstDateRange(days, todayMs) {
  const out = [];
  for (let i = 0; i < days; i++) out.push(kstDate(todayMs - i * 86400 * 1000));
  return out;
}

function cleanPath(raw) {
  let p = String(raw || "").trim();
  if (!p.startsWith("/")) return "";
  p = p.split("#")[0].split("?")[0];
  if (p.length > MAX_PATH) p = p.slice(0, MAX_PATH);
  if (p === "/404.html" || p.startsWith("/404")) return "";
  for (const pre of SKIP_PREFIX) if (p.startsWith(pre)) return "";
  // 경로를 소문자·후행 슬래시로 정규화(정적 사이트 URL 규칙과 동일)
  p = p.replace(/\/index\.html$/, "/");
  if (!p.endsWith("/") && !/\.[a-z0-9]+$/i.test(p)) p += "/";
  return p;
}

function refHost(raw, selfHost) {
  if (!raw) return "";
  try {
    const h = new URL(String(raw)).hostname.toLowerCase().replace(/^www\./, "");
    if (!h || h === selfHost) return "";
    return h.slice(0, 80);
  } catch (_e) {
    return "";
  }
}

async function sha256Hex(text) {
  const buf = await crypto.subtle.digest("SHA-256", new TextEncoder().encode(text));
  return [...new Uint8Array(buf)].slice(0, 12).map((b) => b.toString(16).padStart(2, "0")).join("");
}

async function increment(env, key, ttl) {
  const cur = parseInt((await env.KV.get(key)) || "0", 10) || 0;
  const opts = ttl ? { expirationTtl: ttl } : undefined;
  await env.KV.put(key, String(cur + 1), opts);
}

async function listAll(env, prefix) {
  const keys = [];
  let cursor;
  for (let i = 0; i < 20; i++) {
    const res = await env.KV.list({ prefix, cursor, limit: 1000 });
    for (const k of res.keys) keys.push(k.name);
    if (res.list_complete) break;
    cursor = res.cursor;
  }
  return keys;
}

async function handleHit(request, env) {
  const origin = request.headers.get("origin") || "";
  if (origin && !ALLOWED_ORIGINS.has(origin)) return json({ ok: false, error: "forbidden_origin" }, 403);
  const ua = request.headers.get("user-agent") || "";
  if (BOT_RE.test(ua) || !ua) return new Response(null, { status: 204 });

  let body = {};
  try {
    const text = await request.text();
    if (text.length > 2048) return json({ ok: false, error: "too_large" }, 413);
    body = JSON.parse(text || "{}");
  } catch (_e) {
    return json({ ok: false, error: "bad_json" }, 400);
  }
  const path = cleanPath(body.p);
  if (!path) return new Response(null, { status: 204 });

  const now = Date.now();
  const day = kstDate(now);
  const ref = refHost(body.r, "koktip.com");

  // 일일 랜덤 솔트(2일 TTL) — 실시간 중복 제거용 단방향 해시에만 사용, 원문 IP는 저장 안 함
  const saltKey = `salt:${day}`;
  let salt = await env.KV.get(saltKey);
  if (!salt) {
    salt = crypto.randomUUID();
    await env.KV.put(saltKey, salt, { expirationTtl: 2 * 24 * 3600 });
  }
  const ip = request.headers.get("cf-connecting-ip") || "";
  const visitorHash = await sha256Hex(`${salt}|${ip}|${ua}`);
  const liveKey = `live:${day}:${visitorHash}`;
  const liveSeen = await env.KV.get(liveKey);

  const writes = [
    increment(env, `pv:d:${day}`, DAY_TTL),
    increment(env, `pv:p:${day}:${path}`, DAY_TTL),
  ];
  if (ref) writes.push(increment(env, `ref:${day}:${ref}`, DAY_TTL));
  if (!liveSeen) writes.push(env.KV.put(liveKey, "1", { expirationTtl: LIVE_TTL }));
  await Promise.all(writes);
  // 하루 전체 페이지뷰(누적) — 홈/관리 화면의 총합 표시용
  await increment(env, "pv:total", 0);
  return new Response(null, { status: 204, headers: { "Cache-Control": "no-store" } });
}

async function handleStats(url, env, cors) {
  const now = Date.now();
  const today = kstDate(now);
  let days = parseInt(url.searchParams.get("days") || "7", 10);
  if (!Number.isFinite(days) || days < 1) days = 7;
  if (days > 30) days = 30;
  const range = kstDateRange(days, now);
  const rangeSet = new Set(range);
  const startDay = range[range.length - 1];

  const dayKeys = await listAll(env, "pv:d:");
  const byDay = {};
  for (const k of dayKeys) {
    const d = k.slice("pv:d:".length);
    byDay[d] = parseInt((await env.KV.get(k)) || "0", 10) || 0;
  }
  const series = range.slice().reverse().map((d) => ({ date: d, pv: byDay[d] || 0 }));
  const weekPv = range.reduce((s, d) => s + (byDay[d] || 0), 0);

  // 인기 글: 최근 N일 페이지별 키 합산
  const pageKeys = await listAll(env, "pv:p:");
  const pageTotals = {};
  for (const k of pageKeys) {
    const rest = k.slice("pv:p:".length);
    const date = rest.slice(0, 10);
    if (!rangeSet.has(date)) continue;
    const path = rest.slice(11);
    pageTotals[path] = (pageTotals[path] || 0) + (parseInt((await env.KV.get(k)) || "0", 10) || 0);
  }
  const topPages = Object.entries(pageTotals)
    .map(([path, pv]) => ({ path, pv }))
    .sort((a, b) => b.pv - a.pv || a.path.localeCompare(b.path))
    .slice(0, 10);

  // 유입 경로 호스트
  const refKeys = await listAll(env, "ref:");
  const refTotals = {};
  for (const k of refKeys) {
    const rest = k.slice("ref:".length);
    const date = rest.slice(0, 10);
    if (!rangeSet.has(date)) continue;
    const host = rest.slice(11);
    refTotals[host] = (refTotals[host] || 0) + (parseInt((await env.KV.get(k)) || "0", 10) || 0);
  }
  const topRefs = Object.entries(refTotals)
    .map(([host, pv]) => ({ host, pv }))
    .sort((a, b) => b.pv - a.pv)
    .slice(0, 8);

  // 실시간 접속자: TTL 90초 live 키 개수
  const liveKeys = await listAll(env, "live:");
  const totalPv = parseInt((await env.KV.get("pv:total")) || "0", 10) || 0;

  return json({
    ok: true,
    today,
    days,
    total_pv: totalPv,
    today_pv: byDay[today] || 0,
    range_pv: weekPv,
    live: liveKeys.length,
    series,
    top_pages: topPages,
    top_referrers: topRefs,
    updated_at: new Date(now).toISOString(),
  }, 200, cors);
}

export default {
  async fetch(request, env) {
    const url = new URL(request.url);
    const cors = corsHeaders(request);
    if (request.method === "OPTIONS") {
      return new Response(null, { status: 204, headers: cors });
    }
    if (url.pathname === "/hit" && request.method === "POST") {
      return handleHit(request, env);
    }
    if (url.pathname === "/stats" && request.method === "GET") {
      return handleStats(url, env, cors);
    }
    if (url.pathname === "/" || url.pathname === "/health") {
      return json({ ok: true, service: "koktip-tracker" }, 200, cors);
    }
    return json({ ok: false, error: "not_found" }, 404, cors);
  },
};
