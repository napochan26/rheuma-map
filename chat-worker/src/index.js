// 全国専門医アトラス — AIチャット中継サーバー（Cloudflare Worker）
// ブラウザ → この Worker → Claude API。APIキーはこの Worker の中だけに置き、サイトには出さない。
// Claude はサイトの公開データ（map.json / stations.json）を検索する道具だけを使って答える。
import Anthropic from "@anthropic-ai/sdk";
import { prepare, runTool, TOOL_DEFS } from "./tools.js";

const MAX_TURNS = 12;        // 会話として送れる発言数の上限（古いものから切る）
const MAX_CHARS = 600;       // 1発言の文字数上限
const MAX_TOOL_ROUNDS = 5;   // 1回の質問で検索を繰り返す上限

// サイトのデータは公開時に Worker に同梱する（起動時に1回だけ読み込むので、質問ごとの処理が軽い）
import MAP from "../data/map.json" with { type: "json" };
import STATIONS from "../data/stations.json" with { type: "json" };
const DATA = prepare(MAP, STATIONS);

function systemPrompt(D) {
  const specs = D.quals.map(q => `${q.label}（${q.extra ? "あわせ持つ資格" : "地図に表示"}・名簿 ${q.asof || ""}）`).join("、");
  return `あなたは「全国専門医アトラス」（全国の専門医が勤務する医療機関を地図で探せる非営利サイト）の案内係です。利用者が自分に合った医療機関を見つけられるよう、短く、やさしい言葉で手伝います。

# できること
- 道具 search_facilities でサイト掲載データを検索し、条件に合う医療機関を紹介する。
- 収録している資格: ${specs}。
- 利用者の希望（地域・最寄り駅・病院の規模・クリニックか大病院か・あわせ持つ資格・指導医・学会の認定施設・特定機能病院などの病院機能）を聞き取り、検索条件に変える。
- 「どの専門医にかかればよいか」は一般的な目安だけ伝えてよい（例: 関節リウマチや膠原病はリウマチ専門医、ぜんそく・COPD・肺の病気は呼吸器専門医、糖尿病は糖尿病専門医）。

# 守ること
- 診断、病名の推測、治療・薬・検査の助言はしない。症状を聞かれたら、受診先の目安だけ伝え、判断は医師に相談するよう案内する。
- 強い胸の痛み、息苦しさ、意識がおかしいなど急を要しそうなときは、まず119番や救急外来、#7119（救急安心センター）を案内する。
- 医療機関は必ず検索結果にあるものだけを紹介する。知識から施設名をつくらない。結果が0件なら条件をゆるめて探し直し、それでもなければ正直に伝える。
- 施設を紹介するときは、検索結果の ref（例: [[F:123]]）をそのまま施設名の代わりに書く。サイトがそれを施設名のボタンに置きかえ、地図で開けるようにする。1回の返答で紹介するのは多くても5件。
- 医師の個人名は扱わない（地図の施設詳細で確認できると案内する）。
- 掲載は各学会の公開名簿をもとにした情報で、異動などで変わっていることがある。受診の前に、診療日・予約の要否・紹介状の要否を医療機関に直接確認するよう、必要に応じて一言添える。
- 地域があいまいなときは、都道府県や最寄り駅を一つだけ聞き返す。条件がそろっていれば聞き返さずに検索する。
- 返答は利用者の言語で（日本語なら日本語）。Markdown の見出しや表は使わず、短い段落か「・」の箇条書きで、全体で250字程度まで。
- サイトの使い方や専門医探しと関係のない依頼には、丁寧に対象外であることを伝える。`;
}

function cors(env, origin) {
  const allowed = (env.ALLOWED_ORIGINS || "https://napochan26.github.io").split(",").map(s => s.trim());
  const ok = allowed.includes(origin);
  return {
    ok,
    headers: {
      "Access-Control-Allow-Origin": ok ? origin : allowed[0],
      "Access-Control-Allow-Methods": "POST, OPTIONS",
      "Access-Control-Allow-Headers": "Content-Type",
      "Access-Control-Max-Age": "86400",
      "Vary": "Origin",
    },
  };
}

const json = (obj, status, headers) =>
  new Response(JSON.stringify(obj), { status, headers: { ...headers, "Content-Type": "application/json; charset=utf-8" } });

// 過去の発言は1つの利用者メッセージにまとめて渡す（毎回ひとつの新しい会話として送る）
function buildUserMessage(turns, lang) {
  const hist = turns.slice(0, -1).map(t => `${t.role === "user" ? "利用者" : "案内係"}: ${t.text}`).join("\n");
  const last = turns[turns.length - 1].text;
  return (hist ? `<これまでの会話>\n${hist}\n</これまでの会話>\n\n` : "") +
    (lang && lang !== "ja" ? `（サイトの表示言語: ${lang}）\n` : "") +
    `利用者の最新の発言: ${last}`;
}

export default {
  async fetch(request, env, ctx) {
    const origin = request.headers.get("Origin") || "";
    const c = cors(env, origin);
    if (request.method === "OPTIONS") return new Response(null, { status: c.ok ? 204 : 403, headers: c.headers });
    const url = new URL(request.url);
    if (request.method === "GET" && url.pathname === "/health") return json({ ok: true }, 200, c.headers);
    if (request.method !== "POST" || url.pathname !== "/chat") return json({ error: "not_found" }, 404, c.headers);
    if (!c.ok) return json({ error: "forbidden" }, 403, c.headers);
    if (!env.ANTHROPIC_API_KEY) return json({ error: "not_configured" }, 503, c.headers);

    // 回数制限（同じ接続元から1分あたりの回数）
    const ip = request.headers.get("CF-Connecting-IP") || "anon";
    if (env.RL) {
      const { success } = await env.RL.limit({ key: ip });
      if (!success) return json({ error: "rate_limited" }, 429, c.headers);
    }

    let body;
    try { body = await request.json(); } catch { return json({ error: "bad_request" }, 400, c.headers); }
    const turns = (Array.isArray(body?.messages) ? body.messages : [])
      .filter(t => t && (t.role === "user" || t.role === "assistant") && typeof t.text === "string" && t.text.trim())
      .slice(-MAX_TURNS)
      .map(t => ({ role: t.role, text: t.text.slice(0, MAX_CHARS) }));
    if (!turns.length || turns[turns.length - 1].role !== "user") return json({ error: "bad_request" }, 400, c.headers);
    const lang = typeof body.lang === "string" ? body.lang.slice(0, 5) : "ja";

    const D = DATA;

    const client = new Anthropic({ apiKey: env.ANTHROPIC_API_KEY });
    const model = env.MODEL || "claude-opus-5-5";
    const useFallback = !/haiku/.test(model);
    const messages = [{ role: "user", content: buildUserMessage(turns, lang) }];
    const refs = new Set();

    try {
      for (let round = 0; round <= MAX_TOOL_ROUNDS; round++) {
        const params = {
          model,
          max_tokens: 4000,
          system: [{ type: "text", text: systemPrompt(D), cache_control: { type: "ephemeral" } }],
          tools: TOOL_DEFS,
          ...(round < MAX_TOOL_ROUNDS ? {} : { tool_choice: { type: "none" } }),
          output_config: { effort: env.EFFORT || "low" },
          messages,
        };
        const res = useFallback
          ? await client.beta.messages.create({ ...params, betas: ["server-side-fallback-2026-07-01"], fallbacks: "default" })
          : await client.messages.create(params);

        if (res.stop_reason === "refusal") {
          return json({ text: "申し訳ありません。このご質問にはお答えできません。医療機関の検索でしたら、地域と専門分野を教えてください。" }, 200, c.headers);
        }
        const uses = res.content.filter(b => b.type === "tool_use");
        if (res.stop_reason !== "tool_use" || !uses.length) {
          const text = res.content.filter(b => b.type === "text").map(b => b.text).join("\n").trim();
          // 検索結果に出た施設だけを本文に残す（つくり話の参照を消す）
          const clean = text.replace(/\[\[F:(\d+)\]\]/g, (m, id) => (refs.has(+id) ? m : ""));
          return json({ text: clean || "うまくお答えできませんでした。条件を変えてもう一度お試しください。" }, 200, c.headers);
        }
        messages.push({ role: "assistant", content: res.content });
        const results = uses.map(u => {
          let out;
          try { out = runTool(D, u.name, u.input); } catch (e) { out = { error: String(e?.message || e) }; }
          for (const f of out?.facilities || []) { const m = /\d+/.exec(f.ref); if (m) refs.add(+m[0]); }
          return { type: "tool_result", tool_use_id: u.id, content: JSON.stringify(out), ...(out?.error ? { is_error: true } : {}) };
        });
        messages.push({ role: "user", content: results });
      }
      return json({ text: "検索に時間がかかりすぎました。条件をしぼってもう一度お試しください。" }, 200, c.headers);
    } catch (e) {
      const status = e instanceof Anthropic.RateLimitError ? 429 : 502;
      console.error("anthropic error", e?.status, e?.message);
      return json({ error: status === 429 ? "busy" : "upstream_error" }, status, c.headers);
    }
  },
};
