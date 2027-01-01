"""Regras do Meu Aluguel: custo total, idade do anúncio, filtros e agrupamento. Sem internet e sem disco."""
import math
import hashlib
import re
import unicodedata
from datetime import datetime, timezone

BAIRROS = {"Ponta Negra": (-5.8800, -35.1750), "Capim Macio": (-5.8570, -35.1990)}
CAIXA = (-5.915, -5.838, -35.215, -35.155)  # sul, norte, oeste, leste: área dos dois bairros
LIMITE = 2500


def simples(t):
    t = unicodedata.normalize("NFD", str(t or "")).encode("ascii", "ignore").decode().lower()
    return re.sub(r"[^\S\n]+", " ", t)


def dinheiro(x):
    """Aceita 2500, 'R$ 2.500,00', '2.500' e '5,000.00'."""
    if x is None or isinstance(x, bool):
        return None
    if isinstance(x, (int, float)):
        return float(x) if math.isfinite(x) and x >= 0 else None
    m = re.search(r"\d[\d.,]*", str(x))
    if not m:
        return None
    s = m[0].rstrip(".,")
    d = re.search(r"[.,](\d{1,2})$", s)
    inteiro = re.sub(r"[.,]", "", s[: d.start()] if d else s)
    return float(inteiro + ("." + d[1] if d else "")) if inteiro else None


def bairro_de(*textos):
    for t in textos:
        s = re.sub(r"[-_/]", " ", simples(t))
        achados = [(s.find(simples(b)), b) for b in BAIRROS if simples(b) in s]
        if achados:
            return min(achados)[1]
    return None


_ITENS = {"condominio": r"condominio|\bcond\b", "iptu": r"\biptu\b"}
_GERAL = r"\btaxas\b|\bencargos\b|\btudo\b"
_INC = r"\binclu(?:s[oa]s?|id[oa]s?|indo|i)\b"


def inclusos(texto):
    """O que o anúncio diz estar dentro do valor: conjunto com 'condominio' e/ou 'iptu'."""
    fora = set()
    for frase in re.split(r"[\n;!]|\.(?!\d)", simples(texto)):
        for m in re.finditer(_INC, frase):
            antes, depois = frase[max(0, m.start() - 60):m.start()], frase[m.end():m.end() + 60]
            if re.search(r"\b(nao|sem)\b[^,]{0,25}$", antes) or re.match(r"\s*(n[oa]|pel[oa])\s+(valor d[oa]\s+|taxa d[eo]\s+)?cond", depois):
                continue
            # "o condomínio tem água incluída" fala da água, não do condomínio
            if re.search(r"(condominio|taxa)\b[^,]{0,30}\b(tem|possui|inclui|com|oferece)\b", antes + frase[m.start():m.end()]) and not re.search(r"valor|aluguel|locacao", antes):
                continue
            if re.search(r"(condominio|\bcond\b)[^,]{0,15}\d", antes):
                continue
            perto = antes + " " + depois
            if re.search(_GERAL, perto):
                fora |= {"condominio", "iptu"}
            fora |= {k for k, r in _ITENS.items() if re.search(r, perto)}
    return fora


def frases_inclusas(texto):
    """As frases do próprio anúncio que falam do que está incluso, para a pessoa conferir."""
    saida = []
    for f in re.split(r"[\n;!]|\.(?!\d)", str(texto or "")):
        if inclusos(f):
            m = re.search(r"inclu", f, re.I)
            a = max(0, m.start() - 70) if m else 0
            t = f[a:a + 170].strip()
            saida.append(("…" if a else "") + t + ("…" if len(f) > a + 170 else ""))
    return saida[:3]


def valor_com_taxas(texto):
    """Menor valor que o texto cita como já incluindo as taxas."""
    v = []
    for m in re.finditer(r"r\$\s*([\d.,]+)([^\n]{0,50})", simples(texto)):
        if inclusos("valor " + m[2]):
            n = dinheiro(m[1])
            if n and n >= 300:
                v.append(n)
    return min(v) if v else None


def custo(im, limite=LIMITE):
    """Soma as parcelas conhecidas e diz se cabe. Nunca trata parcela desconhecida como zero."""
    alug, cond, iptu = dinheiro(im.get("aluguel")), dinheiro(im.get("condominio")), dinheiro(im.get("iptu"))
    texto = f"{im.get('titulo') or ''}\n{im.get('descricao') or ''}"
    # valores que a pessoa confirmou com o anunciante valem mais que o texto do anúncio
    dentro = set() if im.get("confirmado") else set(im.get("inclusos") or ()) | inclusos(texto)
    faltam, avisos = [], []
    if not alug:
        return {"total": None, "situacao": "confirmar", "faltam": ["aluguel"], "avisos": [], "iptu_mes": None, "inclusos": sorted(dentro)}
    if cond is None and "condominio" not in dentro:
        casa = simples(im.get("tipo")).startswith("casa") and "cond" not in simples(f"{im.get('tipo')} {texto}")
        m = None if im.get("confirmado") else re.search(r"condominio\s*[:\-–(]?\s*(?:de\s*)?r\$\s*([\d.,]+)", simples(texto))
        cond = dinheiro(m[1]) if m else 0 if casa else None
        if cond is None:
            faltam.append("condomínio")
    # o IPTU costuma vir por ano; valor alto em relação ao aluguel é tratado como anual
    mes = None
    if iptu is not None:
        anual = im.get("iptu_periodo") == "ano" or (im.get("iptu_periodo") != "mes" and iptu > max(200, alug * .12))
        mes = round(iptu / 12 if anual else iptu, 2)
        if anual and iptu:
            avisos.append("IPTU anual dividido por 12")
    elif "iptu" not in dentro:
        faltam.append("IPTU")
    extra = (cond or 0) + (mes or 0)
    conflito = (bool(cond) and "condominio" in dentro) or (bool(mes) and "iptu" in dentro)
    total = round(alug + extra, 2)
    if conflito:
        avisos.append("O texto diz que as taxas estão inclusas, mas o site também mostra cobrança separada")
        situ = "nao" if alug > limite else "cabe" if total <= limite and not faltam else "confirmar"
    else:
        situ = "nao" if total > limite else "confirmar" if faltam else "cabe"
    citado = None if im.get("confirmado") else valor_com_taxas(texto)
    if situ == "nao" and citado and citado <= limite and citado != alug and citado > alug * .5:
        situ = "confirmar"
        avisos.append(f"O texto cita R$ {citado:,.0f} com taxas inclusas".replace(",", "."))
    return {"total": total, "situacao": situ, "faltam": faltam, "avisos": avisos, "iptu_mes": mes, "inclusos": sorted(dentro)}


def data(x):
    try:
        d = datetime.fromisoformat(str(x).strip().replace("Z", "+00:00"))
        return d if d.tzinfo else d.replace(tzinfo=timezone.utc)
    except ValueError:
        return None


def idade(im, agora=None):
    agora = agora or datetime.now(timezone.utc)
    pub, atu = data(im.get("publicado")), data(im.get("atualizado"))
    ref = max([d for d in (pub, atu) if d], default=None)
    if not ref:
        return {"faixa": "sem_data", "dias": None, "dias_publicado": None}
    dias, dp = max(0, (agora - ref).days), max(0, (agora - pub).days) if pub else None
    faixa = "recente" if dias <= 30 else "medio" if dias <= 90 else "antigo"
    if faixa == "recente" and dp is not None and dp > 365:
        faixa = "medio"
    return {"faixa": faixa, "dias": dias, "dias_publicado": dp}


_COMERCIAL = r"comercia|(?:^|\| )salas?\b|\bloja|galpao|terreno|\bponto (?:comerc|para|de esq)|\bmall\b|shopping center|grandes negocios|escritorio|predio|\blotes?\b|\bbox\b|consultorio|fazenda|chacara"


_OUTROS = r"nova parnamirim|parnamirim|neopolis|candelaria|lagoa nova|\btirol\b|petropolis|pitimbu|planalto|cidade satelite|emaus|pium|pirangi|cotovelo|macaiba|extremoz|redinha"


def motivo_fora(im):
    """Por que um anúncio coletado não entra na lista; None se entra."""
    if re.search(_OUTROS, simples(im.get("titulo"))) and not bairro_de(im.get("titulo")):
        return "outro bairro"
    if im.get("bairro") not in BAIRROS:
        return "outro bairro"
    caminho = re.sub(r"[-_/]", " ", (im.get("url") or "").split("//")[-1].partition("/")[2])
    tt = simples(f"{im.get('tipo') or ''} | {im.get('titulo') or ''} | {caminho}")
    if im.get("comercial") or re.search(_COMERCIAL, tt):
        return "comercial"
    if im.get("temporada") or re.search(r"/ ?dia\b|diaria|\btemporada\b(?! prolong)", re.sub(r"\b(nao|sem|exceto)\b[^.|]{0,25}temporada", "", tt)):
        return "temporada"
    a = dinheiro(im.get("aluguel"))
    if a is not None and a < 400:
        return "valor de diária"
    if a is not None and a > 40000:
        return "valor de venda"
    return None


def parecidos(im):
    a, m = dinheiro(im.get("aluguel")), im.get("area")
    if not (a and m and im.get("quartos") is not None):
        return None
    return im["bairro"], round(a), int(im["quartos"]), round(float(m))


_COMUNS = set("""apartamento apto casa flat kitnet studio loft imovel aluguel alugar aluga locacao locar quarto quartos suite suites banheiro vaga vagas mobiliado mobiliada semi
    ponta negra capim macio natal para com sem uma sendo anual bairro avenida rua condominio residencial edificio excelente lindo otimo novo mar vista praia garagem metros""".split())


def _nomes(*t):
    return {w for w in re.findall(r"[a-z]{4,}", simples(" ".join(x or "" for x in t))) if w not in _COMUNS}


def mesmo_imovel(a, b):
    """Preço, área e quartos iguais não bastam: exige nada em conflito e uma prova (rua, prédio, contato ou texto)."""
    for c in ("banheiros", "condominio"):
        if a.get(c) and b.get(c) and abs(float(a[c]) - float(b[c])) > 1e-6 * float(a[c]):
            return False
    ra, rb = _nomes(re.sub(r"\d+", " ", a.get("endereco") or "")), _nomes(re.sub(r"\d+", " ", b.get("endereco") or ""))
    if ra and rb:
        return bool(ra & rb)
    fone = lambda i: re.sub(r"\D", "", str(i.get("whatsapp") or ""))[-8:]
    if fone(a) and fone(a) == fone(b) or _nomes(a.get("titulo"), a.get("endereco")) & _nomes(b.get("titulo"), b.get("endereco")):
        return True
    da, db = (set(re.findall(r"\w{4,}", simples(i.get("descricao") or ""))) for i in (a, b))
    return min(len(da), len(db)) > 12 and len(da & db) / len(da | db) > .6


def agrupa(lista):
    """Junta anúncios do mesmo imóvel vindos de lugares diferentes; o mais novo representa o grupo."""
    def novo(i):
        d = max([x for x in (data(i.get("publicado")), data(i.get("atualizado"))) if x], default=None)
        return d.timestamp() if d else 0
    grupos, saida = {}, []
    for im in sorted(lista, key=novo, reverse=True):
        k = parecidos(im)
        g = next((x for x in grupos.get(k, ()) if mesmo_imovel(x, im)), None) if k else None
        if g is None:
            g = {**im, "outros": [], "frases": frases_inclusas(f"{im.get('titulo') or ''}\n{im.get('descricao') or ''}")}
            saida.append(g)
            if k:
                grupos.setdefault(k, []).append(g)
            continue
        g["outros"].append({"id": im["id"], "fonte": im["fonte"], "url": im["url"], "anunciante": im.get("anunciante")})
        # outro anúncio do mesmo imóvel pode explicar melhor o que está incluso
        g["inclusos"] = sorted(set(g.get("inclusos") or ()) | inclusos(f"{im.get('titulo') or ''}\n{im.get('descricao') or ''}"))
        g["frases"] = list(dict.fromkeys(g["frases"] + frases_inclusas(f"{im.get('titulo') or ''}\n{im.get('descricao') or ''}")))[:3]
        for c in ("condominio", "iptu", "lat", "lon", "whatsapp"):
            if g.get(c) is None and im.get(c) is not None:
                g[c] = im[c]
                if c == "lat":
                    g["lon"], g["aproximado"] = im.get("lon"), im.get("aproximado")
        if len(im.get("fotos") or []) > len(g.get("fotos") or []):
            g["fotos"] = im["fotos"]
    return saida


def codigo(i):
    """Código curto e fixo do imóvel, para ir e voltar numa mensagem."""
    return hashlib.sha256(str(i).encode()).hexdigest()[:6]


def na_area(lat, lon):
    try:
        lat, lon = float(lat), float(lon)
    except (TypeError, ValueError):
        return None
    return (lat, lon) if CAIXA[0] < lat < CAIXA[1] and CAIXA[2] < lon < CAIXA[3] else None
