// Search tools over the site's own published data (map.json, stations.json).
// They run inside the Worker; Claude only sees what these functions return.

export const PREFS = ["北海道","青森県","岩手県","宮城県","秋田県","山形県","福島県","茨城県","栃木県","群馬県","埼玉県","千葉県","東京都","神奈川県","新潟県","富山県","石川県","福井県","山梨県","長野県","岐阜県","静岡県","愛知県","三重県","滋賀県","京都府","大阪府","兵庫県","奈良県","和歌山県","鳥取県","島根県","岡山県","広島県","山口県","徳島県","香川県","愛媛県","高知県","福岡県","佐賀県","長崎県","熊本県","大分県","宮崎県","鹿児島県","沖縄県"];

// full-width → half-width, drop spaces, unify ヶ/ケ, lower-case
export function norm(s) {
  return String(s ?? "")
    .normalize("NFKC")
    .replace(/[\s　]+/g, "")
    .replace(/[ヶヵ]/g, "ケ")
    .toLowerCase();
}

export function prefIndex(name) {
  if (!name) return 0;
  const n = norm(name).replace(/(都|道|府|県)$/, "");
  const i = PREFS.findIndex(p => norm(p).replace(/(都|道|府|県)$/, "") === n);
  return i + 1; // 0 = not found
}

function km(aLat, aLng, bLat, bLng) {
  const R = 6371, r = Math.PI / 180;
  const dLat = (bLat - aLat) * r, dLng = (bLng - aLng) * r;
  const x = Math.sin(dLat / 2) ** 2 + Math.cos(aLat * r) * Math.cos(bLat * r) * Math.sin(dLng / 2) ** 2;
  return 2 * R * Math.asin(Math.sqrt(x));
}

// Turn raw site JSON into lookup-friendly structures (done once per Worker instance).
export function prepare(map, stations) {
  const quals = map.specs.map((s, i) => ({ k: s.k, label: s.label, bit: 1 << i, extra: !!s.extra, noSido: !!s.noSido, asof: s.listDate || s.asof }));
  const mapSpecs = quals.filter(q => !q.extra);
  const F = map.f.map((r, id) => ({
    id, n: r[0], a: r[1], p: r[2], lat: r[3], lng: r[4], cb: r[5], ct: r[7] || [], bd: r[8] || 0, fn: r[9] || [],
    key: norm(r[0] + r[1]), nk: norm(r[0]), ak: norm(r[1]),
  }));
  const muni = (stations?.m || []).map(m => ({ ja: m[0], p: m[2] }));
  const ST = (stations?.s || []).map(s => ({ ja: s[0], k: norm(s[0]).replace(/駅$/, ""), lat: s[2], lng: s[3], m: muni[s[4]] }));
  return { quals, mapSpecs, F, ST, certs: map.certs || [], funcs: map.funcs || [] };
}

function findStation(D, name, pref) {
  const k = norm(name).replace(/駅$/, "").replace(/^(jr|ＪＲ)/i, "");
  if (!k) return { hits: [] };
  let hits = D.ST.filter(s => s.k === k || s.k === "jr" + k);
  if (!hits.length) hits = D.ST.filter(s => s.k.includes(k)).slice(0, 8);
  if (pref) { const inP = hits.filter(s => s.m && s.m.p === pref); if (inP.length) hits = inP; }
  // same-name stations: put the one with the most facilities nearby (≈ busiest area) first
  if (hits.length > 1) {
    const near = s => D.F.reduce((a, f) => a + (Math.abs(f.lat - s.lat) < 0.03 && Math.abs(f.lng - s.lng) < 0.035 ? 1 : 0), 0);
    hits = hits.map(s => [near(s), s]).sort((a, b) => b[0] - a[0]).map(x => x[1]);
  }
  return { hits };
}

export const TOOL_DEFS = [
  {
    name: "search_facilities",
    description:
      "サイトに掲載している医療機関（専門医が勤務する病院・診療所）を条件で検索する。結果は掲載データのみ。" +
      "地域は prefecture（都道府県）・area（市区町村名や住所の一部、例: 世田谷区, 札幌市中央区）・station（駅名、近い順に並ぶ）で指定できる。" +
      "条件に合う施設が0件のときは、条件をゆるめて（範囲を広げる、資格条件を外すなど）もう一度検索する。",
    input_schema: {
      type: "object",
      properties: {
        specialty: { type: "string", enum: ["rheum", "resp", "diab", "any"], description: "rheum=リウマチ専門医, resp=呼吸器専門医, diab=糖尿病専門医, any=いずれか" },
        also_qualifications: {
          type: "array", items: { type: "string", enum: ["sogo", "naika", "seikei", "bronch"] },
          description: "同じ医師があわせ持つ資格（すべて満たす医師がいる施設）。sogo=総合内科専門医, naika=内科専門医, seikei=整形外科専門医, bronch=気管支鏡専門医",
        },
        prefecture: { type: "string", description: "都道府県名（例: 東京都, 大阪, 北海道）" },
        area: { type: "string", description: "市区町村名や住所の一部（例: 横浜市, 世田谷区, 中央区）" },
        station: { type: "string", description: "最寄り駅名（例: 新宿, 梅田）。指定すると駅から近い順に並ぶ" },
        radius_km: { type: "number", description: "station を指定したときの範囲（km）。既定 3" },
        facility_name: { type: "string", description: "施設名の一部（例: 大学病院, 済生会）" },
        shido_only: { type: "boolean", description: "指導医がいる施設に限る" },
        certified_only: { type: "boolean", description: "学会の認定・教育施設に限る" },
        min_beds: { type: "integer", description: "許可病床数の下限（例: 200）。大きな病院を探すとき" },
        hospital_functions: {
          type: "array", items: { type: "string", enum: ["tokutei", "kenshu", "chiiki", "gan"] },
          description: "病院機能。tokutei=特定機能病院, kenshu=臨床研修病院, chiiki=地域医療支援病院, gan=がん診療連携拠点病院",
        },
        clinic_only: { type: "boolean", description: "診療所・クリニック（病床数の記録がない施設）に限る" },
        sort: { type: "string", enum: ["count", "distance", "beds"], description: "並び順。count=専門医が多い順（既定）, distance=駅から近い順, beds=病床数順" },
        limit: { type: "integer", description: "返す件数（1〜10、既定 6）" },
      },
      required: ["specialty"],
      additionalProperties: false,
    },
  },
  {
    name: "find_station",
    description: "駅名から駅の候補（所在地の市区町村・都道府県）を調べる。同名の駅が複数あるときの確認用。",
    input_schema: {
      type: "object",
      properties: { name: { type: "string" }, prefecture: { type: "string" } },
      required: ["name"],
      additionalProperties: false,
    },
  },
];

export function runTool(D, name, input) {
  if (name === "search_facilities") return searchFacilities(D, input || {});
  if (name === "find_station") {
    const p = prefIndex(input?.prefecture);
    const { hits } = findStation(D, input?.name, p);
    return { stations: hits.slice(0, 10).map(s => ({ name: s.ja, city: s.m?.ja || "", prefecture: s.m ? PREFS[s.m.p - 1] : "" })) };
  }
  return { error: "unknown tool" };
}

export function searchFacilities(D, q) {
  const notes = [];
  const spec = q.specialty || "any";
  const shown = spec === "any" ? D.mapSpecs : D.mapSpecs.filter(s => s.k === spec);
  if (!shown.length) return { error: "specialty が不明です" };
  const SM = shown.reduce((a, s) => a | s.bit, 0);
  let RM = 0;
  for (const k of q.also_qualifications || []) { const qq = D.quals.find(x => x.k === k); if (qq) RM |= qq.bit; }
  if (spec !== "any") RM |= SM;

  let pref = 0;
  if (q.prefecture) { pref = prefIndex(q.prefecture); if (!pref) notes.push(`都道府県「${q.prefecture}」が見つからないため無視しました`); }
  const area = q.area ? norm(q.area) : "";
  const fname = q.facility_name ? norm(q.facility_name) : "";

  let origin = null;
  if (q.station) {
    const { hits } = findStation(D, q.station, pref);
    if (!hits.length) notes.push(`駅「${q.station}」が見つかりませんでした`);
    else {
      origin = hits[0];
      const others = hits.slice(1).filter(h => h.m && origin.m && h.m.p !== origin.m.p).slice(0, 3);
      if (others.length) notes.push(`同名の駅が他にもあります: ${others.map(h => `${h.ja}（${PREFS[h.m.p - 1]}${h.m.ja}）`).join("、")}。都道府県を指定すると絞れます`);
    }
  }
  const radius = Math.min(Math.max(Number(q.radius_km) || 3, 0.3), 50);
  const fnIdx = (q.hospital_functions || []).map(k => D.funcs.findIndex(f => f.k === k)).filter(i => i >= 0);
  const shownKeys = shown.map(s => s.k);

  const rows = [];
  for (const f of D.F) {
    if (pref && f.p !== pref) continue;
    if (area && !f.ak.includes(area)) continue;
    if (fname && !f.nk.includes(fname)) continue;
    if (q.min_beds && f.bd < q.min_beds) continue;
    if (q.clinic_only && f.bd) continue;
    if (fnIdx.some(i => !f.fn.includes(i))) continue;
    const certs = f.ct.map(i => D.certs[i]).filter(c => c && shownKeys.includes(c.spec));
    if (q.certified_only && !certs.length) continue;
    let n = 0, sd = 0; const by = {};
    for (const [m, d, c] of f.cb) {
      if (!(m & SM) || (m & RM) !== RM) continue;
      n += c; if (d & SM) sd += c;
      for (const s of shown) if (m & s.bit) by[s.label] = (by[s.label] || 0) + c;
    }
    if (!n) continue;
    if (q.shido_only && !sd) continue;
    let dist = null;
    if (origin) { dist = km(origin.lat, origin.lng, f.lat, f.lng); if (dist > radius) continue; }
    rows.push({ f, n, sd, by, certs, dist });
  }

  const sort = q.sort || (origin ? "distance" : "count");
  if (sort === "distance" && origin) rows.sort((a, b) => a.dist - b.dist);
  else if (sort === "beds") rows.sort((a, b) => b.f.bd - a.f.bd || b.n - a.n);
  else rows.sort((a, b) => b.n - a.n || b.sd - a.sd);

  const limit = Math.min(Math.max(Number(q.limit) || 6, 1), 10);
  const out = {
    matched: rows.length,
    station: origin ? { name: origin.ja, city: origin.m?.ja || "", prefecture: origin.m ? PREFS[origin.m.p - 1] : "", radius_km: radius } : undefined,
    facilities: rows.slice(0, limit).map(({ f, n, sd, by, certs, dist }) => ({
      ref: `[[F:${f.id}]]`,
      name: f.n,
      address: f.a,
      prefecture: PREFS[f.p - 1],
      specialists: by,
      shido: shown.some(s => !s.noSido) ? sd : undefined,
      beds: f.bd || undefined,
      kind: f.bd ? "病院" : "診療所など",
      certified: certs.map(c => c.label),
      functions: f.fn.map(i => D.funcs[i]?.label).filter(Boolean),
      distance_km: dist == null ? undefined : Math.round(dist * 10) / 10,
    })),
  };
  if (notes.length) out.notes = notes;
  return out;
}
