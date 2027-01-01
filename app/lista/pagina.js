{
const $ = s => document.querySelector(s), esc = x => String(x ?? "").replace(/[&<>"']/g, c => `&#${c.charCodeAt(0)};`);
const rs = v => "R$ " + Math.round(v).toLocaleString("pt-BR"), pl = (n, a, b) => n ? `${n} ${n > 1 ? b : a}` : "";
const SERV = { mercado: "Supermercado", padaria: "Padaria", farmacia: "Farmácia", banco: "Banco ou lotérica", lojas: "Lojas", academia: "Academia", saude: "Saúde", comida: "Restaurante ou café", onibus: "Ponto de ônibus" };
const PE = ["mercado", "padaria", "farmacia", "banco", "lojas", "academia"], FILTROS = ["pe", "cabe", "q2", "mob", "pn", "cm"];
let L_ = [], aba = "lista", liga = new Set(), mapa, pinos, fav = {};
try { const v = JSON.parse(localStorage.getItem("escolhas-v1") || "{}"); if (v && typeof v === "object" && !Array.isArray(v)) fav = v; } catch { }
const guarda = () => { try { localStorage.setItem("escolhas-v1", JSON.stringify(fav)); } catch { } };
let vistos = null, sobre = {};
try { const v = JSON.parse(localStorage.getItem("vistos-v1")); if (Array.isArray(v)) vistos = new Set(v); } catch { }
const novo = i => vistos && !i.ids.some(x => vistos.has(x));
const tem = i => Object.hasOwn(fav, i.id), perto = i => i.perto && PE.every(s => (i.perto[s]?.[0] ?? 99) <= 15);
const tracos = i => [pl(i.quartos, "quarto", "quartos"), pl(i.banheiros, "banheiro", "banheiros"), pl(i.vagas, "vaga", "vagas"), i.area ? Math.round(i.area) + " m²" : "", i.mobiliado ? "mobiliado" : "", i.pet ? "aceita animais" : ""].filter(Boolean).join(" · ");
const selo = i => i.situacao === "cabe" ? `<span class="selo ok">Valor completo, com taxas</span>` : `<span class="selo">Falta confirmar ${esc(i.faltam.join(" e ") || "as taxas")}</span>`;
const preco = i => `<span class="preco">${i.total == null ? "Valor a confirmar" : rs(i.total)} <small>${i.total == null ? "" : i.situacao === "cabe" ? "por mês" : "+ o que falta"}</small></span>`;
const quando = d => d == null ? "" : d === 0 ? "Anúncio de hoje" : d === 1 ? "Anúncio de ontem" : `Anúncio de ${d} dias atrás`;
const fotos = i => `<div class="fotos" tabindex="0" aria-label="Fotos, deslize para o lado">${i.fotos.map((f, n) => `<img src="${esc(f)}" alt="Foto ${n + 1}" loading="lazy" referrerpolicy="no-referrer">`).join("")}</div>`;

const mostra = () => L_.filter(i => aba === "fav" ? tem(i) : (!liga.has("pe") || perto(i)) && (!liga.has("cabe") || i.situacao === "cabe") && (!liga.has("q2") || i.quartos >= 2) && (!liga.has("mob") || i.mobiliado) && (liga.has("pn") === liga.has("cm") || i.bairro === (liga.has("pn") ? "Ponta Negra" : "Capim Macio")));
const cartao = i => `<article data-id="${esc(i.id)}">${fotos(i)}<span class="n">${novo(i) ? "<b>Novo</b> " : ""}${i.fotos.length > 1 ? `${i.fotos.length} fotos` : "1 foto"}</span><button class="cor" aria-pressed="${tem(i)}" aria-label="Gostei">${tem(i) ? "♥" : "♡"}</button>
<button class="abre">${preco(i)}${selo(i)}<strong>${esc(i.titulo)}</strong><span>${esc(tracos(i))}</span><span class="sub">${esc([i.endereco, i.bairro].filter(Boolean).join(", "))}</span>${liga.has("pe") && i.perto ? `<span class="pe">A pé: ${PE.map(s => `${SERV[s].toLowerCase()} ${i.perto[s][0]} min`).join(", ")}</span>` : ""}${fav[i.id] ? `<span class="sub">Seu recado: ${esc(fav[i.id])}</span>` : ""}<span class="mais">Ver detalhes</span></button></article>`;

function desenha() {
  const l = mostra();
  for (const a of ["lista", "mapa", "fav"]) $("#a-" + a).setAttribute("aria-pressed", a === aba);
  FILTROS.forEach(f => $("#f-" + f).setAttribute("aria-pressed", liga.has(f)));
  $("#filtros").hidden = aba === "fav"; $("#lista").hidden = aba === "mapa"; $("#mapa").hidden = aba !== "mapa";
  const sem = aba === "mapa" ? l.filter(i => i.lat == null).length : 0;
  $("#conta").textContent = aba === "fav" ? (l.length ? "Confira e envie. Você pode voltar e mudar quando quiser." : "") + (sumiram() ? ` ${pl(sumiram(), "escolhido saiu", "escolhidos saíram")} dos sites e não aparece mais aqui.` : "") : pl(l.length, "imóvel", "imóveis") + (liga.has("pe") ? " com mercado, padaria, farmácia, banco, lojas e academia a até 15 minutos andando" : "") + (sem ? `. ${sem} não aparecem no mapa porque o anúncio não diz onde ficam.` : "") + (aba === "lista" ? [L_.filter(novo).length && !liga.size ? `, ${pl(L_.filter(novo).length, "novo", "novos")} desde a sua última visita` : "", sobre.em ? `. Lista de ${new Date(sobre.em).toLocaleDateString("pt-BR", { weekday: "long", day: "2-digit", month: "2-digit" })}.` : ""].join("") : "");
  if (aba !== "mapa") $("#lista").innerHTML = l.map(cartao).join("") || `<p class="vazio">${aba === "fav" ? "Você ainda não escolheu nenhum. Toque no coração dos imóveis que gostar." : "Nenhum imóvel com esses filtros. Desmarque algum."}</p>`;
  else desenhaMapa(l);
  rodape();
}
const sumiram = () => Object.keys(fav).filter(k => !L_.some(i => i.id === k)).length;
function mensagem() {
  const l = L_.filter(tem);
  return `Minhas escolhas (${l.length}):\n\n` + l.map((i, n) => `${n + 1}) ${i.titulo.slice(0, 60)}${i.total == null ? "" : ", " + rs(i.total)} [${i.id}]${fav[i.id] ? `\nRecado: ${fav[i.id].replace(/\s+/g, " ")}` : ""}`).join("\n\n");
}
function rodape() {
  const n = L_.filter(tem).length; $("#quantos").textContent = n || ""; $("#envia").hidden = !n;
  $("#zap").href = "https://wa.me/?text=" + encodeURIComponent(mensagem()); $("#zap").textContent = `Enviar ${n} pelo WhatsApp`; $("#copia").textContent = "Copiar";
}
function marca(id) { if (Object.hasOwn(fav, id)) delete fav[id]; else fav[id] = ""; guarda(); rodape(); return Object.hasOwn(fav, id); }

function abre(id) {
  const i = L_.find(x => x.id === id), d = $("#ficha"); if (!i) return; d.dataset.id = id;
  const mapaUrl = i.lat == null ? "" : `https://www.google.com/maps/search/?api=1&query=${i.lat},${i.lon}`;
  d.innerHTML = `<div class="barra"><button class="fecha">Voltar</button><button class="gosto" aria-pressed="${tem(i)}">${tem(i) ? "♥ Escolhido" : "♡ Gostei"}</button></div>
  <div class="quadro">${fotos(i)}${i.fotos.length > 1 ? `<button class="seta v" aria-label="Foto anterior">‹</button><button class="seta p" aria-label="Próxima foto">›</button>` : ""}</div>
  <div class="corpo"><h2>${esc(i.titulo)}</h2>${preco(i)}<p>${selo(i)}</p><p>${esc(tracos(i))}</p><p class="sub">${esc([i.endereco, i.bairro].filter(Boolean).join(", "))}${i.dias == null ? "" : ". " + quando(i.dias)}</p>
  <div class="links">${/^https:\/\//.test(i.url) ? `<a href="${esc(i.url)}" target="_blank" rel="noopener noreferrer">Ver o anúncio no site</a>` : ""}${mapaUrl ? `<a href="${mapaUrl}" target="_blank" rel="noopener">${i.aprox ? "Ver a região no Google Maps" : "Ver no Google Maps"}</a>` : ""}</div>
  <h3>Recado sobre este imóvel</h3><textarea id="recado" rows="2" maxlength="300" placeholder="Ex.: adorei a varanda, mas achei a cozinha pequena">${esc(fav[id] || "")}</textarea>
  ${i.perto ? `<h3>Andando a partir daqui${i.aprox ? " (estimado)" : ""}</h3><ul>${Object.entries(SERV).map(([s, n]) => `<li><span>${n}<small>${esc(i.perto[s]?.[1] || "")}</small></span><span>${i.perto[s] ? i.perto[s][0] + " min" : "longe"}</span></li>`).join("")}</ul>` : ""}
  ${i.texto ? `<h3>O que diz o anúncio</h3><div class="texto">${esc(i.texto)}</div>` : ""}</div>`;
  if (!d.open) d.showModal(); d.scrollTop = 0;
}
function desenhaMapa(l) {
  if (!mapa) {
    mapa = L.map("mapa", { maxZoom: 19 }).setView([-5.873, -35.184], 14);
    mapa.attributionControl.setPrefix(false).addAttribution('© <a href="https://www.openstreetmap.org/copyright" target="_blank" rel="noopener">OpenStreetMap</a>');
    pinos = L.layerGroup().addTo(mapa);
    L.tileLayer("https://tile.openstreetmap.org/{z}/{x}/{y}.png", { maxZoom: 19 }).addTo(mapa);
  }
  mapa.invalidateSize(); pinos.clearLayers(); const p = l.filter(i => i.lat != null);
  for (const i of p) L.marker([i.lat, i.lon], { title: i.titulo, icon: L.divIcon({ className: "pino" + (tem(i) ? " fav" : ""), iconSize: null, iconAnchor: [26, 14], html: i.total == null ? "?" : rs(i.total) }) }).on("click", () => abre(i.id)).addTo(pinos);
  if (p.length) mapa.fitBounds(L.latLngBounds(p.map(i => [i.lat, i.lon])).pad(.05), { maxZoom: 16 });
}
for (const a of ["lista", "mapa", "fav"]) $("#a-" + a).onclick = () => { aba = a; desenha(); scrollTo(0, $("header").offsetHeight); };
FILTROS.forEach(f => $("#f-" + f).onclick = () => { liga.has(f) ? liga.delete(f) : liga.add(f); desenha(); });
$("#lista").onclick = e => {
  const id = e.target.closest("article")?.dataset.id, c = e.target.closest(".cor"); if (!id) return;
  if (!c) return abre(id);
  const s = marca(id); if (aba === "fav") desenha(); else { c.setAttribute("aria-pressed", s); c.textContent = s ? "♥" : "♡"; }
};
const passa = n => { const f = $("#ficha .fotos"); f?.scrollBy({ left: n * f.clientWidth }); };
$("#ficha").onclick = e => {
  const t = e.target, id = $("#ficha").dataset.id, g = t.closest(".gosto");
  if (t.closest(".fecha")) $("#ficha").close(); else if (t.closest(".v")) passa(-1); else if (t.closest(".p")) passa(1);
  else if (g) { const s = marca(id); g.setAttribute("aria-pressed", s); g.textContent = s ? "♥ Escolhido" : "♡ Gostei"; if (!s) $("#recado").value = ""; }
};
$("#ficha").onkeydown = e => { if (e.target.id !== "recado" && (e.key === "ArrowLeft" || e.key === "ArrowRight")) passa(e.key === "ArrowLeft" ? -1 : 1); };
$("#ficha").oninput = e => { if (e.target.id !== "recado") return; fav[$("#ficha").dataset.id] = e.target.value.trim(); guarda(); rodape(); const g = $("#ficha .gosto"); g.setAttribute("aria-pressed", true); g.textContent = "♥ Escolhido"; };
$("#ficha").onclose = () => { const y = scrollY; desenha(); scrollTo(0, y); };
$("#copia").onclick = async () => { try { await navigator.clipboard.writeText(mensagem()); $("#copia").textContent = "Copiado"; } catch { $("#copia").textContent = "Não copiou"; } };
document.addEventListener("error", e => { if (e.target.tagName === "IMG" && e.target.closest(".fotos")) { const f = e.target.parentNode; e.target.remove(); if (!f.children.length) f.innerHTML = '<p class="vazio">A foto não abriu. Veja no anúncio.</p>'; } }, true);

// a lista vem da internet toda vez que o app abre ou volta para a tela
let lido = 0, versao = "";
async function carrega() {
  const pega = n => fetch(n + "?" + Date.now(), { cache: "no-store" }).then(r => { if (!r.ok) throw 0; return r.json(); });
  try {
    const [s] = await pega("sobre.json"); lido = Date.now();
    if (s.em === versao) return;
    const l = await pega("imoveis.json");
    sobre = s; versao = s.em;
    for (const i of l) { const velho = i.ids.find(x => x !== i.id && Object.hasOwn(fav, x)); if (velho) { if (!Object.hasOwn(fav, i.id)) fav[i.id] = fav[velho]; delete fav[velho]; } }  // o mesmo imóvel pode voltar por outro anúncio
    L_ = l.sort((a, b) => novo(b) - novo(a)); guarda(); if (!$("#ficha").open) desenha();
    try { localStorage.setItem("vistos-v1", JSON.stringify([...new Set([...(vistos || []), ...l.flatMap(i => i.ids)])].slice(-3000))); } catch { }
  } catch { if (!L_.length) $("#conta").textContent = "Os imóveis não carregaram. Confira a internet e abra de novo."; }
}
document.addEventListener("visibilitychange", () => { if (!document.hidden && Date.now() - lido > 60000) carrega(); });
carrega();
if ("serviceWorker" in navigator) navigator.serviceWorker.register("guarda.js").catch(() => { });
if (!matchMedia("(display-mode:standalone)").matches && !navigator.standalone && /iPhone|iPad|Android/i.test(navigator.userAgent)) {
  $("#instala").hidden = false;
  $("#instala").textContent = /Android/i.test(navigator.userAgent) ? "Para virar um app no celular: toque nos três pontinhos do navegador e em Adicionar à tela inicial." : "Para virar um app no celular: abra no Safari, toque em Compartilhar e em Adicionar à Tela de Início.";
}
}
