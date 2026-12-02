"""Página do assistente, servida pelas duas APIs (local e pública): voz, foto da mesa, regra e jogada.

Fluxo da voz: o navegador grava pelo microfone (MediaRecorder) -> /v1/transcrever (Whisper com o vocabulário
do jogo) -> o texto aparece na caixa e segue para /v1/perguntar ou /v1/jogada/resolver -> a resposta pode ser
lida em voz alta pelo próprio navegador (speechSynthesis, sem custo de servidor).
O microfone só funciona em contexto seguro: https (versão pública) ou localhost.
"""

from __future__ import annotations

from html import escape

ATRIBUICAO_HTML = """This work includes material from the System Reference Document 5.2.1 ("SRD 5.2.1") by Wizards of
  the Coast LLC, available at <a href="https://www.dndbeyond.com/srd">https://www.dndbeyond.com/srd</a>. The SRD 5.2.1
  is licensed under the Creative Commons Attribution 4.0 International License, available at
  <a href="https://creativecommons.org/licenses/by/4.0/legalcode">https://creativecommons.org/licenses/by/4.0/legalcode</a>."""


def pagina(publica: bool, limite_min: int = 10, limite_dia: int = 60, max_audio_s: int = 30) -> str:
    if publica:
        sub = ("Pergunte uma regra de D&amp;D ou narre uma jogada, digitando ou pela voz. As regras vêm do "
               "<b>SRD 5.2.1</b> (em inglês), com a página citada; se a regra não estiver no material, o "
               "assistente prefere não responder.")
        rodape = (f"Limites: {limite_min} pedidos por minuto e {limite_dia} por dia; áudio de até {max_audio_s} s. "
                  "O áudio é transcrito neste servidor e descartado; o texto e as fotos são enviados ao Gemini "
                  f"(Google).<br><br>{ATRIBUICAO_HTML}")
    else:
        sub = ("Versão local de teste. Pergunte uma regra ou narre uma jogada, digitando ou pela voz. As respostas "
               "vêm do corpus configurado neste computador, com a página citada.")
        rodape = "Rodando no seu computador: o áudio é transcrito aqui (Whisper na GPU, se houver)."
    return (_MODELO.replace("{{SUB}}", sub).replace("{{RODAPE}}", rodape)
            .replace("{{MAX_AUDIO}}", str(int(max_audio_s))).replace("{{TITULO}}", escape("Assistente de Mestre")))


_MODELO = """<!doctype html><html lang="pt-BR"><head><meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>{{TITULO}}</title>
<style>
:root { --fundo:#f6f7f9; --cartao:#fff; --texto:#1f2328; --suave:#59636e; --borda:#d1d9e0; --acento:#7a2e1f;
  --ok:#1a7f37; --ruim:#cf222e; }
@media (prefers-color-scheme: dark) { :root { --fundo:#0f1115; --cartao:#171a20; --texto:#e6e8eb;
  --suave:#9aa4ae; --borda:#2c323b; --acento:#e0895f; --ok:#3fb950; --ruim:#f85149; } }
* { box-sizing:border-box } body { margin:0; background:var(--fundo); color:var(--texto);
  font:16px/1.55 system-ui, -apple-system, "Segoe UI", sans-serif; }
main { max-width:760px; margin:0 auto; padding:28px 16px 48px; }
h1 { font-size:1.5rem; margin:0 0 4px } .sub { color:var(--suave); margin:0 0 18px }
.abas { display:flex; gap:6px; margin-bottom:-1px } .abas button { margin:0; background:transparent;
  color:var(--suave); border:1px solid var(--borda); border-bottom:0; border-radius:10px 10px 0 0; }
.abas button.ativa { background:var(--cartao); color:var(--texto) }
.cartao { background:var(--cartao); border:1px solid var(--borda); border-radius:10px; padding:16px; margin:14px 0 }
.entrada { margin-top:0; border-top-left-radius:0 }
textarea { width:100%; min-height:84px; padding:10px; border-radius:8px; border:1px solid var(--borda);
  background:var(--fundo); color:var(--texto); font:inherit; resize:vertical }
.acoes { display:flex; flex-wrap:wrap; gap:8px; align-items:center; margin-top:10px }
button, .botao { padding:9px 16px; border:0; border-radius:8px; background:var(--acento); color:#fff;
  font:inherit; font-weight:600; cursor:pointer } button:disabled { opacity:.6; cursor:wait }
.sec { background:transparent; color:var(--texto); border:1px solid var(--borda) }
.gravando { background:var(--ruim); color:#fff; border-color:var(--ruim) }
label.voz { color:var(--suave); font-size:.9rem; display:flex; gap:6px; align-items:center; margin-left:auto }
.chip { display:inline-flex; gap:8px; align-items:center; font-size:.85rem; margin-top:10px; padding:3px 10px;
  border:1px solid var(--borda); border-radius:999px } .chip button { padding:0 4px; background:none; color:var(--suave) }
.ex { display:flex; flex-wrap:wrap; gap:6px; margin-top:10px } .ex span { font-size:.85rem; padding:3px 9px;
  border:1px solid var(--borda); border-radius:999px; cursor:pointer; color:var(--suave) }
.resp { white-space:pre-wrap } .fontes { color:var(--suave); font-size:.9rem; margin-top:10px }
.meta { color:var(--suave); font-size:.8rem; margin-top:8px } .abst { border-left:4px solid var(--acento) }
.res { font-weight:700; font-size:1.1rem } .res.bom { color:var(--ok) } .res.mau { color:var(--ruim) }
table { border-collapse:collapse; margin-top:8px; font-size:.9rem } td { padding:2px 10px 2px 0; vertical-align:top }
footer { color:var(--suave); font-size:.8rem; margin-top:28px } a { color:var(--acento) }
.escondido { display:none }
</style></head><body><main>
<h1>Assistente de Mestre</h1>
<p class="sub">{{SUB}}</p>
<div class="abas"><button id="aba-p" class="ativa">Pergunta de regra</button><button id="aba-j">Resolver jogada</button></div>
<div class="cartao entrada">
  <textarea id="q" maxlength="300"></textarea>
  <div class="acoes">
    <button id="b">Perguntar</button>
    <button id="mic" class="sec" title="Gravar pelo microfone (até {{MAX_AUDIO}} s)">🎙️ Gravar</button>
    <label class="botao sec" id="lbl-foto" title="Ler os dados rolados numa foto da mesa">📷 Foto da mesa
      <input id="foto" type="file" accept="image/*" capture="environment" class="escondido"></label>
    <label class="voz"><input type="checkbox" id="falar"> ler a resposta em voz alta</label>
  </div>
  <div id="rolagem" class="escondido"></div>
  <div class="ex" id="ex"></div>
</div>
<div id="out"></div>
<footer>Demonstração do TCC "Assistente de Mestre" (BI Master, PUC-Rio). Código e avaliação:
  <a href="https://github.com/rvopvaz02/assistente-mestre-dnd">github.com/rvopvaz02/assistente-mestre-dnd</a>.
  {{RODAPE}}</footer>
</main>
<script>
const MAX_AUDIO = {{MAX_AUDIO}};
const EX = {
  pergunta: ["Quanto a meia-cobertura soma na CA?", "Estou caído: ataques contra mim têm vantagem?",
             "Quanto dano causa uma queda?", "O que a ação Esquivar faz?"],
  jogada: ["Ataco o goblin atrás de meia-cobertura: tirei 14 no d20, +5 de ataque, CA dele é 15.",
           "Teste de resistência de Destreza CD 13: rolei 9 e tenho +3.",
           "Ataque com vantagem contra o orc caído: d20 deu 7 e 16, +4, CA 13."]
};
const $ = id => document.getElementById(id);
const q = $("q"), b = $("b"), out = $("out"), mic = $("mic");
let modo = "pergunta", rolagem = null;

function el(tag, cls, txt) { const x = document.createElement(tag); if (cls) x.className = cls;
  if (txt !== undefined) x.textContent = txt; return x; }
function falar(t) {
  if (!$("falar").checked || !window.speechSynthesis || !t) return;
  speechSynthesis.cancel();
  const u = new SpeechSynthesisUtterance(t.replace(/\\[\\d+\\]/g, "")); u.lang = "pt-BR"; speechSynthesis.speak(u);
}
function trocar(m) {
  modo = m; $("aba-p").classList.toggle("ativa", m === "pergunta"); $("aba-j").classList.toggle("ativa", m === "jogada");
  b.textContent = m === "pergunta" ? "Perguntar" : "Resolver";
  q.placeholder = m === "pergunta" ? "Ex.: Quanto a meia-cobertura soma na CA?"
    : "Narre a jogada: ação, valor do d20, bônus, CA ou CD e condições (cobertura, vantagem...).";
  const ex = $("ex"); ex.replaceChildren();
  for (const e of EX[m]) { const s = el("span", "", e); s.onclick = () => { q.value = e; enviar(); }; ex.appendChild(s); }
}
$("aba-p").onclick = () => trocar("pergunta"); $("aba-j").onclick = () => trocar("jogada");

async function chamar(url, opts) {
  const r = await fetch(url, opts); let d = {};
  try { d = await r.json(); } catch (e) {}
  if (!r.ok) throw new Error(d.mensagem || (d.detail && JSON.stringify(d.detail)) || ("Erro " + r.status));
  return d;
}
function novoCartao(titulo) { const c = el("div", "cartao"); out.prepend(c); c.appendChild(el("div", "meta", titulo)); return c; }
function fontes(card, lista) {
  if (!lista || !lista.length) return;
  const f = el("div", "fontes"); f.appendChild(el("b", "", "Fontes: "));
  f.appendChild(document.createTextNode(lista.join("  ·  "))); card.appendChild(f);
}

async function enviar() {
  const texto = q.value.trim(); if (texto.length < 3) return;
  b.disabled = true; const rot = b.textContent; b.textContent = "Consultando...";
  const card = novoCartao(texto);
  try {
    if (modo === "pergunta") {
      const d = await chamar("/v1/perguntar", { method: "POST", headers: { "Content-Type": "application/json" },
                                                body: JSON.stringify({ pergunta: texto }) });
      if (d.status === "abstencao") card.classList.add("abst");
      card.appendChild(el("div", "resp", d.resposta));
      fontes(card, (d.fontes || []).map(x => "[" + x.ref + "] " + x.citacao));
      card.appendChild(el("div", "meta", (d.cache ? "do cache · " : "") + d.latencia_s + " s"));
      falar(d.resposta);
    } else {
      const d = await chamar("/v1/jogada/resolver", { method: "POST", headers: { "Content-Type": "application/json" },
                                                      body: JSON.stringify({ texto, rolagem }) });
      const j = d.jogada || {}, res = j.resultado || "indeterminado";
      const bom = ["acerto", "acerto_critico", "sucesso"].includes(res), mau = ["erro", "erro_automatico", "falha"].includes(res);
      card.appendChild(el("div", "res" + (bom ? " bom" : mau ? " mau" : ""), res.replace("_", " ").toUpperCase()));
      if (j.explicacao) card.appendChild(el("div", "resp", j.explicacao));
      const t = el("table");
      const linha = (k, v) => { if (v === undefined || v === null || v === "" || (Array.isArray(v) && !v.length)) return;
        const tr = el("tr"); tr.appendChild(el("td", "meta", k)); tr.appendChild(el("td", "", Array.isArray(v) ? v.join("; ") : String(v))); t.appendChild(tr); };
      linha("d20", j.d20); linha("total", j.total); linha("CA/CD efetiva", j.alvo_efetivo);
      linha("bônus", (j.bonus || []).map(a => a.origem + " " + (a.valor >= 0 ? "+" : "") + a.valor));
      linha("ajustes", (j.ajustes_alvo || []).map(a => a.origem + " " + (a.valor >= 0 ? "+" : "") + a.valor));
      linha("não resolvido", j.nao_resolvido); linha("erros", j.erros);
      card.appendChild(t);
      fontes(card, [...new Set((j.ajustes_alvo || []).map(a => a.fonte).filter(Boolean))]);
      const v = d.verificacao || {};
      card.appendChild(el("div", "meta", (v.confere ? "✔ conferido com o que as ferramentas devolveram"
        : "⚠ corrigido pela verificação: " + (v.divergencias || []).join("; ")) + " · " + d.latencia_s + " s"));
      falar(j.explicacao || res);
    }
  } catch (e) { card.appendChild(el("div", "resp", e.message || "Falha de rede. Tente de novo.")); }
  finally { b.disabled = false; b.textContent = rot; }
}
b.onclick = enviar;
q.addEventListener("keydown", e => { if (e.key === "Enter" && (e.ctrlKey || e.metaKey)) enviar(); });

// ---------- voz ----------
let gravador = null, partes = [], cronometro = null;
async function iniciarGravacao() {
  if (!navigator.mediaDevices || !window.MediaRecorder) { alert("Este navegador não grava áudio."); return; }
  let stream;
  try { stream = await navigator.mediaDevices.getUserMedia({ audio: true }); }
  catch (e) { alert("Sem acesso ao microfone: " + e.message); return; }
  partes = []; gravador = new MediaRecorder(stream);
  gravador.ondataavailable = e => { if (e.data.size) partes.push(e.data); };
  gravador.onstop = () => { stream.getTracks().forEach(t => t.stop()); transcrever(new Blob(partes, { type: gravador.mimeType })); };
  gravador.start();
  const t0 = Date.now(); mic.classList.add("gravando");
  const tique = () => { const s = Math.floor((Date.now() - t0) / 1000); mic.textContent = "⏹ Parar  0:" + String(s).padStart(2, "0");
    if (s >= MAX_AUDIO) pararGravacao(); };
  tique(); cronometro = setInterval(tique, 250);
}
function pararGravacao() {
  clearInterval(cronometro); mic.classList.remove("gravando");
  if (gravador && gravador.state !== "inactive") gravador.stop();
}
async function transcrever(blob) {
  mic.disabled = true; mic.textContent = "Transcrevendo...";
  const fd = new FormData(); const ext = (blob.type.split("/")[1] || "webm").split(";")[0];
  fd.append("audio", blob, "gravacao." + ext);
  try {
    const d = await chamar("/v1/transcrever", { method: "POST", body: fd });
    q.value = d.texto;
    if (d.texto && d.texto.trim().length >= 3) enviar();
    else novoCartao("🎙️").appendChild(el("div", "resp", "Não entendi o áudio. Tente de novo, mais perto do microfone."));
  } catch (e) { novoCartao("🎙️").appendChild(el("div", "resp", e.message)); }
  finally { mic.disabled = false; mic.textContent = "🎙️ Gravar"; }
}
mic.onclick = () => (gravador && gravador.state === "recording") ? pararGravacao() : iniciarGravacao();

// ---------- foto da mesa ----------
$("foto").onchange = async ev => {
  const f = ev.target.files[0]; ev.target.value = ""; if (!f) return;
  const card = novoCartao("📷 " + f.name);
  const fd = new FormData(); fd.append("foto", f);
  try {
    const d = await chamar("/v1/mesa", { method: "POST", body: fd });
    const dados = d.dados || [];
    card.appendChild(el("div", "resp", dados.length
      ? "Dados: " + dados.map(x => x.tipo + " = " + (x.valor ?? "?") + (x.confianca && x.confianca !== "alta" ? " (" + x.confianca + ")" : "")).join(", ")
      : "Nenhum dado parado na foto."));
    if (d.observacoes) card.appendChild(el("div", "meta", d.observacoes));
    if (dados.some(x => x.tipo === "d20")) {
      rolagem = { dados }; trocar("jogada");
      const r = $("rolagem"); r.className = "chip"; r.replaceChildren(el("span", "", "Rolagem da foto: " +
        dados.filter(x => x.tipo === "d20").map(x => "d20 = " + x.valor).join(", ") + " (vale mais que o número falado)"));
      const x = el("button", "", "✕"); x.title = "Descartar a rolagem da foto";
      x.onclick = () => { rolagem = null; r.className = "escondido"; }; r.appendChild(x);
    }
  } catch (e) { card.appendChild(el("div", "resp", e.message)); }
};
trocar("pergunta");
</script></body></html>"""
