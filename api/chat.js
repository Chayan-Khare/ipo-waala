// IPO Dost AI — free API chain: Gemini -> Groq -> OpenRouter -> Cerebras -> Pollinations.
// Keys Vercel Environment Variables se aati hain (GEMINI_API_KEY, GROQ_API_KEY,
// OPENROUTER_API_KEY, CEREBRAS_API_KEY). Jo key nahi hai wo skip ho jati hai.
// Sab fail ho toh {reply:null} — frontend apne live-data assistant se jawab deta hai.

async function callGemini(system, messages) {
  const key = process.env.GEMINI_API_KEY;
  if (!key) return null;
  const models = ["gemini-2.5-flash-lite", "gemini-2.5-flash", "gemini-2.0-flash-lite"];
  for (const model of models) {
    try {
      const r = await fetch(
        `https://generativelanguage.googleapis.com/v1beta/models/${model}:generateContent?key=${key}`,
        {
          method: "POST",
          headers: { "Content-Type": "application/json" },
          body: JSON.stringify({
            systemInstruction: { parts: [{ text: system }] },
            contents: messages.map(m => ({
              role: m.role === "assistant" ? "model" : "user",
              parts: [{ text: m.content }]
            })),
            generationConfig: { maxOutputTokens: 600, temperature: 0.7 }
          })
        }
      );
      if (!r.ok) continue;
      const d = await r.json();
      const text = d.candidates?.[0]?.content?.parts?.map(p => p.text).join("");
      if (text) return text;
    } catch (e) { /* agla model/provider try karo */ }
  }
  return null;
}

async function callOpenAICompat(url, key, models, system, messages) {
  if (!key) return null;
  for (const model of models) {
    try {
      const r = await fetch(url, {
        method: "POST",
        headers: { "Content-Type": "application/json", Authorization: `Bearer ${key}` },
        body: JSON.stringify({
          model,
          messages: [{ role: "system", content: system }, ...messages],
          max_tokens: 600,
          temperature: 0.7
        })
      });
      if (!r.ok) continue;
      const d = await r.json();
      const text = d.choices?.[0]?.message?.content;
      if (text) return text;
    } catch (e) { /* agla try karo */ }
  }
  return null;
}

async function callPollinations(system, messages) {
  try {
    const r = await fetch("https://text.pollinations.ai/", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({
        messages: [{ role: "system", content: system }, ...messages],
        model: "openai-fast"
      })
    });
    if (!r.ok) return null;
    const text = await r.text();
    if (!text || text.includes("Free limit reached")) return null;
    return text;
  } catch (e) { return null; }
}

module.exports = async (req, res) => {
  if (req.method !== "POST") { res.status(405).json({ reply: null }); return; }
  const { messages = [], context = "" } = req.body || {};
  const system =
    "Tum IPO WAALA website ke 'IPO Dost AI' ho. Hinglish mein dost jaise jawab do, short aur saaf. " +
    "Neeche diye live IPO data ke hisaab se hi number batao, khud se number mat banao. " +
    "Expert Decision ka rule: last day 3 PM se pehle PENDING, uske baad sirf QIB subscription 5x se zyada hai toh APPLY warna AVOID. " +
    "Ye educational jankari hai, investment advice nahi — guarantee kabhi mat do.\n\nLIVE DATA:\n" + context;
  const clean = messages.slice(-8).map(m => ({
    role: m.role === "assistant" ? "assistant" : "user",
    content: String(m.content || "").slice(0, 1000)
  }));
  const providers = [
    () => callGemini(system, clean),
    () => callOpenAICompat("https://api.groq.com/openai/v1/chat/completions",
      process.env.GROQ_API_KEY, ["openai/gpt-oss-120b", "openai/gpt-oss-20b"], system, clean),
    () => callOpenAICompat("https://openrouter.ai/api/v1/chat/completions",
      process.env.OPENROUTER_API_KEY,
      ["meta-llama/llama-3.3-70b-instruct:free", "google/gemini-2.0-flash-exp:free"], system, clean),
    () => callOpenAICompat("https://api.cerebras.ai/v1/chat/completions",
      process.env.CEREBRAS_API_KEY, ["gpt-oss-120b"], system, clean),
    () => callPollinations(system, clean)
  ];
  for (const provider of providers) {
    const reply = await provider();
    if (reply) { res.status(200).json({ reply }); return; }
  }
  res.status(200).json({ reply: null });
};
