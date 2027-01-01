"""Coleta de anúncios nos sites que permitem. Respeita o robots.txt e não contorna bloqueios."""
import html
import json
import os
import re
import ssl
import time
import urllib.error
import urllib.request
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timedelta, timezone
from urllib.parse import urljoin, urlsplit

from regras import LIMITE, bairro_de, data, dinheiro, idade, motivo_fora, na_area, simples

AGENTE = "Mozilla/5.0 (compatible; MeuAluguel/1.0)"
SEGURO = ssl.create_default_context(cafile="/etc/ssl/cert.pem" if os.path.exists("/etc/ssl/cert.pem") else None)
PAUSA = .4
SLUGS = ("ponta-negra", "capim-macio")
DESAFIO = re.compile(r"just a moment|cf-chl|verifica[cç][aã]o de seguran[cç]a|access denied|attention required", re.I)


class Recusado(Exception):
    """O site não quer acesso automático."""


# ---------- acesso ----------
def regras_robots(txt):
    regras, grupo, lendo = [], [], False
    for l in txt.splitlines():
        l = l.split("#")[0].strip()
        if ":" not in l:
            continue
        k, v = (x.strip() for x in l.split(":", 1))
        k = k.lower()
        if k == "user-agent":
            grupo = grupo + [v] if lendo else [v]
            lendo = True
        else:
            lendo = False
            if k in ("allow", "disallow") and v and "*" in grupo:
                fim = v.endswith("$")
                r = ".*".join(re.escape(p) for p in v.rstrip("$").split("*")) + ("$" if fim else "")
                regras.append((len(v), k == "allow", re.compile(r)))
    return regras


def permitido(regras, url):
    u = urlsplit(url)
    c = (u.path or "/") + ("?" + u.query if u.query else "")
    v = [(n, ok) for n, ok, r in regras if r.match(c)]
    return max(v)[1] if v else True


class Site:
    def __init__(self, base):
        self.base, self.regras, self.ultimo = base, None, 0

    def _pede(self, url):
        time.sleep(max(0, self.ultimo + PAUSA - time.time()))
        req = urllib.request.Request(url, headers={"User-Agent": AGENTE, "Accept-Language": "pt-BR,pt;q=0.9", "Accept": "text/html,application/xml,*/*"})
        try:
            with urllib.request.urlopen(req, timeout=25, context=SEGURO) as r:
                return r.read(12_000_000).decode(r.headers.get_content_charset() or "utf-8", "replace")
        finally:
            self.ultimo = time.time()

    def abre(self, url):
        url = urljoin(self.base, url)
        if self.regras is None:
            try:
                self.regras = regras_robots(self._pede(urljoin(self.base, "/robots.txt")))
            except urllib.error.HTTPError as e:
                if e.code in (401, 403):
                    raise Recusado("o site não permite acesso automático")
                self.regras = []
        if not permitido(self.regras, url):
            raise Recusado("página fechada para robôs")
        try:
            t = self._pede(url)
        except urllib.error.HTTPError as e:
            if e.code in (401, 403, 429):
                raise Recusado(f"o site recusou o acesso ({e.code})")
            raise
        if len(t) < 20000 and DESAFIO.search(t):
            raise Recusado("o site pediu verificação")
        return t


# ---------- leitura ----------
def inteiro(x):
    m = re.search(r"\d+", str(x if x is not None else ""))
    return int(m[0]) if m else None


def decimal(x):
    v = dinheiro(x)
    return v if v else None


def novo(fonte, chave, url, **c):
    im = dict(id=f"{fonte}:{chave}", fonte=fonte, url=url, titulo="", tipo="", bairro=None, endereco="", aluguel=None, condominio=None, iptu=None, iptu_periodo=None,
              quartos=None, suites=None, banheiros=None, vagas=None, area=None, fotos=[], lat=None, lon=None, aproximado=True, descricao="", anunciante="", whatsapp=None,
              publicado=None, atualizado=None, mobiliado=None, pet=None, local=False)
    im.update(c)
    im["titulo"] = re.sub(r"[*\s]+", " ", html.unescape(im["titulo"] or "")).strip()[:180]
    im["descricao"] = (im["descricao"] or "").strip()[:4000]
    t = simples(im["titulo"] + "\n" + im["descricao"])
    if im["mobiliado"] is None:
        im["mobiliado"] = False if re.search(r"(nao|sem) mobili|semi ?-?mobiliad", t) else True if re.search(r"\bmobiliad", t) else None
    if im["pet"] is None:
        im["pet"] = False if re.search(r"nao (se )?(aceit|permit)\w*[^.\n]{0,15}(animai|pet)|sem (pet|animai)", t) else True if re.search(r"(aceit|permit)\w*[^.\n]{0,12}(animai|pet)|pet friendly", t) else None
    return im


def blocos_ld(h):
    def anda(o):
        if isinstance(o, dict):
            yield o
            for v in o.values():
                yield from anda(v)
        elif isinstance(o, list):
            for v in o:
                yield from anda(v)
    for b in re.findall(r"<script[^>]*ld\+json[^>]*>(.*?)</script>", h, re.S | re.I):
        try:
            yield from anda(json.loads(b, strict=False))
        except ValueError:
            pass


def le_chaves(h):
    """Anúncios completos embutidos na página de lista do Chaves na Mão."""
    partes = []
    for p in re.findall(r'self\.__next_f\.push\(\[1,("(?:[^"\\]|\\.)*")\]\)', h):
        try:
            partes.append(json.loads(p))
        except ValueError:
            pass
    t = "".join(partes)
    bruto = t.encode("utf-8", "surrogatepass")
    textos = {}
    for m in re.finditer(rb"(?:^|[\n\]}\"])?([0-9a-f]{1,4}):T([0-9a-f]+),", bruto):
        textos[m[1].decode()] = bruto[m.end():m.end() + int(m[2], 16)].decode("utf-8", "ignore")
    fotos, dec, vistos = {}, json.JSONDecoder(), {}
    for m in re.finditer(r'"pictures":(?=\{)', t):
        try:
            l = dec.raw_decode(t, m.end())[0].get("list") or []
        except ValueError:
            continue
        if isinstance(l, list) and l and isinstance(l[0], str) and l[0].count("/") >= 2:
            fotos[l[0].split("/")[1]] = [f"https://www.chavesnamao.com.br/imn/0640x0400/N/imoveis/{f}" for f in l if isinstance(f, str)][:25]
    for o in _com_preco(t, dec):
        if o.get("transaction") not in ("RENT", "SALE_RENT", "BOTH") or o.get("active") is False or not (isinstance(o.get("publisher"), dict) and isinstance(o.get("location"), dict)):
            continue
        g = lambda *k: _fundo(o, *k)
        desc = o.get("descriptionRaw") or o.get("description") or ""
        if re.fullmatch(r"\$[0-9a-f]+", desc):
            desc = textos.get(desc[1:], "")
        desc = re.sub(r"<br\s*/?>", "\n", desc)
        desc = html.unescape(re.sub(r"<[^>]+>", "", desc))
        b = g("location", "neighborhood", "name")
        rua, num = g("location", "street", "name"), g("location", "street", "addressNumber")
        ponto = na_area(g("location", "geoposition", "lat"), g("location", "geoposition", "lon"))
        fone = next(iter(g("publisher", "phones", "whatsapp") or []), None) if g("publisher", "phones", "public") else None
        per = simples(g("prices", "iptuPeriod"))
        i = str(o["id"])
        cheio = lambda x: sum(v not in (None, "", []) for v in x.values())
        antes = vistos.get(i)
        vistos[i] = novo("Chaves na Mão", i, urljoin("https://www.chavesnamao.com.br", o.get("url") or ""), titulo=o.get("title"), tipo=g("realtyType", "name") or "", bairro=bairro_de(b), endereco=", ".join(str(x) for x in (rua, num) if x and re.search(r"\w", str(x)) and "encontrad" not in str(x)),
                         aluguel=dinheiro(g("prices", "rawPrice")), condominio=_cobra(g("prices", "condominiumFee")), iptu=_cobra(g("prices", "iptuValue")),
                         iptu_periodo="ano" if "an" in per or "year" in per else "mes" if "mes" in per or "men" in per or "month" in per else None,
                         quartos=g("bedrooms", "count"), suites=g("suites", "count"), banheiros=g("bathrooms", "count"), vagas=g("garages", "count"), area=decimal(g("area", "useful") or g("area", "total")),
                         fotos=fotos.get(i, []), lat=ponto and ponto[0], lon=ponto and ponto[1], aproximado=g("location", "publicAddress") is not True, descricao=desc, anunciante=g("publisher", "name") or "", whatsapp=fone,
                         publicado=o.get("createdAt"), atualizado=o.get("updatedAt"), comercial=o.get("category") not in (None, "residential"), pet=True if o.get("petFriendly") else None)
        if antes and cheio(antes) > cheio(vistos[i]):
            vistos[i] = antes
    total = re.search(r"<h1[^>]*>(?:<[^>]+>)*\s*([\d.]+)\s", h)
    return list(vistos.values()), int(total[1].replace(".", "")) if total else None


def _com_preco(t, dec):
    for m in re.finditer(r'"rawPrice"', t):
        i = m.start()
        for _ in range(400):
            i = t.rfind("{", 0, i)
            if i < 0:
                break
            try:
                o, fim = dec.raw_decode(t, i)
            except ValueError:
                continue
            if fim > m.start() and isinstance(o, dict) and o.get("id") and "prices" in o:
                yield o
                break


def _fundo(o, *k):
    for x in k:
        o = o.get(x) if isinstance(o, dict) else None
    return None if isinstance(o, str) and o.startswith("$") and not o.startswith("$ ") else o


def _cobra(x):
    """Zero num portal quer dizer 'não preenchido', não 'de graça'."""
    v = dinheiro(x)
    return v if v and v >= 5 else None


def le_loft(h):
    m = re.search(r'id="__NEXT_DATA__"[^>]*>(.*?)</script>', h, re.S)
    saida, total = {}, None
    def anda(o):
        nonlocal total
        if isinstance(o, dict):
            if "totalListings" in o:
                total = o["totalListings"]
            if "rentalPrice" in o and "address" in o and o.get("id"):
                saida.setdefault(o["id"], o)
            for v in o.values():
                anda(v)
        elif isinstance(o, list):
            for v in o:
                anda(v)
    if m:
        anda(json.loads(m[1]))
    l = []
    for i, o in saida.items():
        if o.get("transactionType") not in (None, "FOR_RENT", "FOR_SALE_AND_RENT", "FOR_RENT_AND_SALE"):
            continue
        e = o["address"]
        p = na_area(e.get("lat"), e.get("lng"))
        link = re.search(r'https://loft\.com\.br/imovel/[^"?\\]*/' + re.escape(i), h)
        tipo = {"apartment": "Apartamento", "house": "Casa", "studio": "Studio", "flat": "Flat"}.get(o.get("homeType"), o.get("homeType") or "")
        q = o.get("bedrooms")
        l.append(novo("Loft", i, link[0] if link else f"https://loft.com.br/imovel/{i}", titulo=f"{tipo or 'Imóvel'}{f' com {q} quarto' + ('s' if q > 1 else '') if q else ''} na {e.get('streetName') or e.get('neighborhood')}", tipo=tipo,
                      bairro=bairro_de(e.get("neighborhood")) if e.get("city") == "Natal" else None, endereco=", ".join(str(x) for x in (e.get("streetName"), e.get("number"), e.get("complexName")) if x), aluguel=dinheiro(o.get("rentalPrice")),
                      condominio=_cobra(o.get("complexFee")), iptu=_cobra(o.get("propertyTax")), quartos=q, suites=o.get("suits"), banheiros=o.get("restrooms"), vagas=o.get("parkingSpots"), area=decimal(o.get("area")),
                      fotos=[f"https://static.loft.com.br/portais/homes/{i}/{o.get('image_thumbnail') or 'banner_thumbnail.jpg'}"], lat=p and p[0], lon=p and p[1], descricao=o.get("description"), anunciante=o.get("agencyName") or "",
                      publicado=o.get("createdAt"), atualizado=o.get("updatedAt"), comercial=o.get("usageType") not in (None, "residential"), temporada=o.get("rentalPeriod") not in (None, "MONTHLY"),
                      mobiliado=True if "FURNISHED" in (o.get("unitFeatures") or []) else None))
    return l, total


def le_rentola(h):
    l = {}
    for o in blocos_ld(h):
        of = o.get("offers")
        if o.get("@type") != "RealEstateListing" or not isinstance(of, dict):
            continue
        io = of.get("itemOffered") or {}
        en = io.get("address") or {}
        geo = io.get("geo") or {}
        p = na_area(geo.get("latitude"), geo.get("longitude"))
        url = o.get("url") or of.get("url") or ""
        ft = o.get("image") or []
        nome = o.get("name") or ""
        l[url] = novo("Rentola", url.rsplit("-", 1)[-1], url, titulo="", tipo=next((t for t in ("Studio", "Flat", "Kitnet", "Casa", "Cobertura") if t.lower() in nome.lower()), "Apartamento"),
                      bairro=bairro_de(en.get("streetAddress"), nome, url), endereco=(en.get("streetAddress") or "").split(", Ponta Negra")[0].split(", Capim Macio")[0], aluguel=dinheiro(of.get("price")),
                      quartos=inteiro(_fundo(io, "numberOfBedrooms", "value") if isinstance(io.get("numberOfBedrooms"), dict) else io.get("numberOfBedrooms")), area=decimal(_fundo(io, "floorSize", "value")),
                      banheiros=inteiro(io.get("numberOfBathroomsTotal")), fotos=([ft] if isinstance(ft, str) else list(ft))[:25], lat=p and p[0], lon=p and p[1], descricao=o.get("description") if nome[:30] not in (o.get("description") or "") else "", publicado=of.get("validFrom") or o.get("datePosted"))
        i = l[url]
        i["titulo"] = ", ".join(x for x in (i["tipo"], f"{i['quartos']} quarto{'s' if i['quartos'] > 1 else ''}" if i["quartos"] else "", f"{i['area']:.0f} m²" if i["area"] else "", i["endereco"].split(",")[0]) if x)
    return list(l.values())


_FIM = re.compile(r"(im[oó]veis|an[uú]ncios|op[cç][oõ]es)\s+(semelhantes|similares|relacionad[oa]s|dispon[ií]veis|recomendad[oa]s|parecid[oa]s)|veja tamb[eé]m|voc[eê] tamb[eé]m|outros im[oó]veis|quem viu", re.I)
_TIPOS = ("Kitnet", "Studio", "Flat", "Loft", "Cobertura", "Casa em condomínio", "Apartamento", "Casa")


def texto_de(h):
    t = re.sub(r"<(script|style|noscript|svg|form)\b[^>]*>.*?</\1>", " ", h, flags=re.S | re.I)
    t = html.unescape(re.sub(r"<[^>]+>", "|", t))
    return re.sub(r"(\|\s*)+", "|", re.sub(r"\s+", " ", t))


def _num(t, nomes):
    """'2 quartos', '2|Quartos' ou 'Quartos: 2'."""
    m = re.search(rf"(?<![\d.,])(\d{{1,2}})\s*\|?\s*(?:{nomes})", t, re.I) or re.search(rf"(?:{nomes})\w*\s*\)?\s*[:|]?\s*\|?\s*(\d{{1,2}})(?![\d.,]|\s*\|?\s*(?:su[ií]te|vaga|banh|quarto|dorm|m²))", t, re.I)
    return int(m[1]) if m else None


def _meta(h, nome):
    for m in re.finditer(r"<meta\b[^>]*>", h, re.I):
        if re.search(rf'(?:property|name)=["\']{re.escape(nome)}["\']', m[0], re.I):
            c = re.search(r'content=(["\'])(.*?)\1', m[0], re.S)
            if c:
                return html.unescape(c[2]).strip()
    return ""


def _fotos(h, url, capa, ld):
    """Fotos do imóvel: as da pasta com o código dele ou, sem isso, as da mesma pasta da capa."""
    from urllib.parse import unquote
    limpo = unquote(html.unescape(h)).replace("\\/", "/")
    achadas = []
    for x in re.findall(r'(?:https?:/)?/[^\s"\'<>()\\,|]+?\.(?:jpe?g|png|webp)', limpo, re.I):
        x = urljoin(url, x[x.rfind("http"):] if x.rfind("http") > 0 else x)
        if x not in achadas and not re.search(r"logo|icon|site/uploads|/assets?/|funcionario|avatar|preview|banner|/_next/|default", x, re.I):
            achadas.append(x)
    cod = re.findall(r"[a-zA-Z]*\d{3,}", urlsplit(url).path)
    cod = re.sub(r"^T\d(?=[A-Z]{2})", "", cod[-1]) if cod else None
    suas = [x for x in achadas if cod and f"/{cod}/" in x]
    if len(suas) < 2:
        capa = urljoin(url, unquote(capa)) if capa else ""
        nome = capa.split("?")[0].rsplit("/", 1)[-1]
        pasta = next((x.rsplit("/", 1)[0] for x in achadas if nome and x.endswith("/" + nome) and "/img/" not in x), capa.rsplit("/", 1)[0])
        corte = _FIM.search(limpo, max(0, limpo.find("<h1")) + 2000)
        antes = limpo[:corte.start()] if corte else limpo
        suas = [x for x in achadas if pasta and x.startswith(pasta + "/") and x.rsplit("/", 1)[-1] in antes] or ([capa] if capa.startswith("http") and not re.search("logo|preview", capa) else [])
    vistos, fim = set(), []
    for x in (ld if len(ld) > len(suas) else suas):
        k = x.rsplit("/", 1)[-1].rsplit(".", 1)[0]
        if k not in vistos:
            vistos.add(k)
            fim.append(x)
    return fim


def le_pagina(h, url, fonte, chave=None, local=False, atualizado=None):
    """Lê a ficha de um imóvel em qualquer site. Campo que não achar fica vazio, para conferir depois."""
    t = texto_de(h)
    h1 = re.search(r"<h1[^>]*>(.*?)</h1>", h, re.S | re.I)
    h1 = re.sub(r"\s+", " ", html.unescape(re.sub(r"<[^>]+>", " ", h1[1]))).strip() if h1 else ""
    tit = re.search(r"<title[^>]*>(.*?)</title>", h, re.S | re.I)
    pag = html.unescape(tit[1]).strip() if tit else ""
    og = _meta(h, "og:title")
    serve = lambda x: len(x) > 12 and not re.search(r"^\W*(os melhores|im[oó]veis|home|in[ií]cio)|-{3}", x, re.I)
    fala = lambda x: bairro_de(x) or any(simples(y) in simples(x) for y in _TIPOS)
    titulo = next((x for x in (h1, og, pag) if serve(x) and fala(x)), None) or next((x for x in (h1, og, pag) if serve(x)), pag)
    desc = _meta(h, "og:description") or _meta(h, "description")
    ini = max(0, t.find(titulo[:40]) if titulo else 0)
    corte = _FIM.search(t, ini + 400)
    corpo = t[ini:corte.start() if corte else None]
    ld, geo, fotos, pub, atu, ldesc = None, None, [], None, None, ""
    for o in blocos_ld(h):
        tp = o.get("@type")
        tp = tp[0] if isinstance(tp, list) and tp else tp
        if tp in ("RealEstateListing", "Product", "Apartment", "House", "Residence", "SingleFamilyResidence", "Accommodation", "RentAction", "Offer"):
            pub, atu = pub or o.get("datePosted") or o.get("datePublished"), atu or o.get("dateModified")
            pr = o.get("price") or _fundo(o, "offers", "price") or _fundo(o, "priceSpecification", "price")
            ld = ld or dinheiro(pr)
            g = o.get("geo") if isinstance(o.get("geo"), dict) else {}
            geo = geo or na_area(g.get("latitude"), g.get("longitude"))
            if isinstance(o.get("description"), str) and len(o["description"]) > len(ldesc):
                ldesc = re.sub(r"<[^>]+>", "\n", html.unescape(o["description"]))
            im = o.get("image")
            for f in im if isinstance(im, list) else [im]:
                f = f.get("url") if isinstance(f, dict) else f
                if isinstance(f, str) and f.startswith("http") and f not in fotos:
                    fotos.append(f)
    if not geo:
        pares = {na_area(a, b) for a, b in re.findall(r"(-5\.[89]\d{3,})[^\d-]{1,40}(-35\.[12]\d{3,})", h)} - {None}
        geo = pares.pop() if len(pares) == 1 else None
    # preço: o mensal escrito na página vale mais que o dos dados embutidos, que pode ser o de venda
    v = r"R\$\s*\|?\s*([\d.,]+)"
    m = (re.search(v + r"(?:\s*\|?\s*,?\s*\|?\s*\d{0,2})?\s*\|?\s*/\s*\|?\s*m[eê]s", corpo) or re.search(r"(?:loca[cç][aã]o|aluguel|alugar)\s*\|?\s*:?\s*(?:a partir de\s*)?\|?\s*" + v, corpo, re.I))
    alug = dinheiro(m[1]) if m else None
    if not alug:
        alug = ld if ld and 300 <= ld <= 40000 else None
    if not alug:
        for x in re.finditer(v, corpo):
            n = dinheiro(x[1])
            if n and 400 <= n <= 40000 and not re.search(r"cond|iptu|taxa", corpo[max(0, x.start() - 22):x.start()], re.I):
                alug = n
                break
    if not alug:
        m = re.search(v + r"(?:\s*\|?\s*,?\s*\|?\s*\d{0,2})?\s*\|?\s*/\s*\|?\s*m[eê]s", t[ini:])
        alug = dinheiro(m[1]) if m else None
    mc = re.search(r"cond(?:om[ií]nio|\.)?\s*(?:\([^)]{0,12}\))?\s*:?\s*\|?\s*" + v, corpo, re.I)
    mi = re.search(r"IPTU\s*(?:\(?(mensal|anual)\)?)?\s*:?\s*\|?\s*" + v, corpo, re.I)
    ma = re.search(r"(?<![\d.,])(\d{2,3}(?:[.,]\d{1,2})?)\s*\|?\s*m(?:²|2|\|?\s*2)", corpo)
    nome = simples(f"{titulo} {url} {pag}".replace("-", " "))
    fotos = _fotos(h, url, _meta(h, "og:image"), fotos)
    md = re.search(r"Descri[cç][aã]o(?: do im[oó]vel)?\s*\|(.{60,3500}?)(?=\|(?:Localiza|Caracter|Estrutura|Entre em contato|Mapa|Fale|Simul|Infraestrutura)|$)", corpo, re.I | re.S)
    limpa = lambda x: re.sub(r"\s*\|\s*", "\n", x).strip()
    opcoes = [limpa(md[1]) if md else "", "" if re.search(r"(\.\.\.|…)\s*$", ldesc) else ldesc, "" if re.search(r"(\.\.\.|…)\s*$", desc) else desc]
    desc = max(opcoes, key=len)
    if len(desc) < 80:
        desc = limpa(corpo[:2500])
    fone = re.search(r"(?:wa\.me/|whatsapp\.com/send/?\?phone=)\+?(\d{10,13})", h)
    im = novo(fonte, chave or url, url, titulo=titulo, tipo=next((x for x in _TIPOS if simples(x) in nome), ""), bairro=bairro_de(titulo, url, pag, corpo[:900]), aluguel=alug, condominio=_cobra(mc[1]) if mc else None,
              iptu=_cobra(mi[2]) if mi else None, iptu_periodo={"mensal": "mes", "anual": "ano"}.get((mi[1] or "").lower()) if mi else None, quartos=_num(corpo, r"quartos?|dorm(?:it[oó]rios?)?s?\b"), suites=_num(corpo, r"su[ií]tes?"),
              banheiros=_num(corpo, r"banheiros?|banh\."), vagas=_num(corpo, r"vagas?|garagens?"), area=decimal(ma[1]) if ma else None, fotos=fotos[:25], lat=geo and geo[0], lon=geo and geo[1], descricao=desc, whatsapp=fone[1] if fone else None,
              publicado=pub if data(pub) else None, atualizado=atualizado or (atu if data(atu) else None), local=local, anunciante=fonte if local else "")
    aluga, vende = re.search(r"alug|loca[cr]|/mes", nome), re.search(r"\bvend|comprar", nome)
    im["venda"] = bool(vende and not aluga) or not (aluga or re.search(r"/\s*\|?\s*m[eê]s|\|\s*(loca[cç][aã]o|aluguel|alugar)\s*\|", corpo, re.I))
    return im


# ---------- fontes ----------
def de_chaves(anota, guardados):
    tudo, totais = {}, []
    def bairro(b):
        s = Site("https://www.chavesnamao.com.br")
        pags = [f"/imoveis-para-alugar/rn-natal/{b}/"] + [f"/apartamentos-para-alugar/rn-natal/{b}/{q}" for q in ("", "1-quarto/", "2-quartos/", "3-quartos/")]
        pags += [f"/imoveis-para-alugar/rn-natal/{b}/{q}/" for q in ("1-quarto", "2-quartos", "3-quartos")] + [f"/{t}-para-alugar/rn-natal/{b}/" for t in ("casas", "flat", "kitnet")]
        ruas = []
        for n, p in enumerate(pags):
            try:
                h = s.abre(p)
            except urllib.error.HTTPError:
                continue  # categoria que não existe no bairro
            l, total = le_chaves(h)
            if n == 0:
                totais.append(total or 0)
            tudo.update({i["id"]: i for i in l})
            anota(f"{len(tudo)} anúncios lidos")
            ruas += [x for x in re.findall(r"/apartamentos-para-alugar/rn-natal/bairros/[a-z0-9-]+/", h) if x not in ruas]
        for p in ruas[:14]:  # páginas por rua alcançam anúncios que não cabem na primeira página do bairro
            try:
                tudo.update({i["id"]: i for i in le_chaves(s.abre(p))[0]})
            except urllib.error.HTTPError:
                continue
            anota(f"{len(tudo)} anúncios lidos")
    with ThreadPoolExecutor(2) as ex:
        list(ex.map(bairro, SLUGS))
    completa_chaves(list(tudo.values()), guardados, anota)
    return [i for i in tudo.values() if not i.get("sumiu")], sum(totais)


def de_loft(anota):
    s, tudo, totais = Site("https://loft.com.br"), {}, 0
    for b in SLUGS:
        for t in ("imoveis", "apartamentos", "casas"):
            try:
                l, total = le_loft(s.abre(f"/aluguel/{t}/rn/natal/{b}_natal_rn"))
            except urllib.error.HTTPError:
                continue
            if t == "imoveis":
                totais += total or 0
            tudo.update({i["id"]: i for i in l})
            anota(f"{len(tudo)} anúncios lidos")
    return list(tudo.values()), totais


def de_rentola(anota, guardados):
    s, tudo = Site("https://rentola.com.br"), {}
    for b in SLUGS:
        for t in ("alugar", "alugar/apartamento", "alugar/casa"):
            try:
                tudo.update({i["id"]: i for i in le_rentola(s.abre(f"/{t}/natal-{b}"))})
            except urllib.error.HTTPError:
                continue
            anota(f"{len(tudo)} anúncios lidos")
    completa_rentola(tudo.values(), guardados)
    return list(tudo.values()), None


_B = "(?:ponta-negra|capim-macio)"
LOCAIS = {  # nome: (endereço, listas, formato do link da ficha, usar o mapa do site)
    "Igama": ("https://igamainvestimento.com.br", [f"/alugar/rn/natal/{b}" for b in SLUGS], rf"/(?:comprar-ou-)?alugar/rn/natal/{_B}/[\w-]+/\d+$", False),
    "Emobi": ("https://emobiimobiliaria.com.br", ["/empreendimentos?negociacao=aluguel"], r"/empreendimentos/\d+/[^?]*(?:alug|loca)[^?]*$", rf"/empreendimentos/\d+/(?=.*(?:alug|loca)).*{_B}"),
    "Catalogue": ("https://www.catalogueimoveis.com.br", [f"/alugar/{b}-natal-rn" for b in SLUGS] + [f"/alugar/{b}-natal-rn/apartamentos" for b in SLUGS], rf"/imovel/locacao/[^?]*{_B}[^?]*/\d+$", False),
    "Caio Fernandes": ("https://caiofernandes.com.br", ["/imoveis/aluguel"], r"/imoveis/(?!aluguel$|locacao$|venda$)[\w-]+$", rf"/imoveis/[\w-]*{_B}[\w-]*$"),
    "Da Hora": ("https://www.dahoraimoveis.com.br", ["/imoveis?finalidade=aluguel"], r"/imoveis/[\w-]+-\d+$", False),
    "Procuradoria de Imóveis": ("https://procuradoriadeimoveis.com.br", [], None, rf"/imovel/(?!terreno|sala|loja|casa-comercial|ponto|galpao|predio)[\w.-]*{_B}"),
    "Habitacional": ("https://habitacionalonline.com.br", [], None, rf"/imovel/(?!terreno|sala|loja|casa-comercial|ponto|galpao|predio)[\w.-]*{_B}"),
    "Filgueira": ("https://www.filgueiraimobiliaria.com.br", ["/locacao/"], r"/locacao/[\w-]+-\d+$", rf"/locacao/[\w-]*{_B}[\w-]*$"),
    "Tertuliano Rêgo": ("https://www.tertulianorego.com.br", ["/apartamentos-para-alugar-em-natal", "/imoveis-para-alugar-em-natal", "/imoveis-para-alugar-em-natal?p=2"], r"/imovel/\w+$", False),
    "Guia RN": ("https://www.guiarnimoveis.com.br", [f"/bairro/natal/{b}" for b in SLUGS] + ["/imovel/?finalidade=locacao"], rf"/imovel/\d+/[\w-]*locacao[\w-]*{_B}[\w-]*$", rf"/imovel/\d+/[\w-]*locacao[\w-]*{_B}[\w-]*$"),
}


def mapa_do_site(s, formato):
    """Endereços do sitemap e a data de alteração, quando ela varia de verdade."""
    fila, vistos, achados, datas = [s.base + "/sitemap.xml"], set(), {}, set()
    while fila and len(vistos) < 14:
        u = fila.pop(0)
        if u in vistos:
            continue
        vistos.add(u)
        try:
            x = s.abre(u)
        except (Recusado, OSError):
            continue
        if "<sitemapindex" in x:
            fila += [html.unescape(i) for i in re.findall(r"<loc>\s*(.*?)\s*</loc>", x)]
            continue
        for m in re.finditer(r"<url>(.*?)</url>", x, re.S):
            l, d = re.search(r"<loc>\s*(.*?)\s*</loc>", m[1], re.S), re.search(r"<lastmod>\s*(.*?)\s*<", m[1])
            if l:
                if d:
                    datas.add(d[1][:10])
                if re.search(formato, l[1]):
                    achados[html.unescape(l[1])] = d and d[1]
    return achados if len(datas) > 3 else dict.fromkeys(achados)


def de_local(nome, anota, guardados):
    base, listas, formato, mapa = LOCAIS[nome]
    s, links = Site(base), {}
    for p in listas:
        for x in re.findall(r'href=["\']([^"\']+)', s.abre(p)):
            u = urljoin(base, html.unescape(x)).rstrip("/")
            if urlsplit(u).netloc.removeprefix("www.") == urlsplit(base).netloc.removeprefix("www.") and re.search(formato, u):
                links.setdefault(u, None)
    if mapa:
        links.update(mapa_do_site(s, mapa))
    saida, agora = [], datetime.now(timezone.utc)
    for n, (u, mod) in enumerate(sorted(links.items(), key=lambda x: (x[1] or "", x[0]), reverse=True)[:70]):
        g = guardados.get(u)
        if g and g["mod"] == mod and agora - datetime.fromisoformat(g["lido"]) < timedelta(hours=20):
            im = g["im"]
        else:
            try:
                im = le_pagina(s.abre(u), u, nome, local=True, atualizado=mod)
            except urllib.error.HTTPError:
                continue
            guardados[u] = {"lido": agora.isoformat(), "mod": mod, "im": im}
        if not im["venda"] and im["aluguel"]:
            saida.append(im)
        anota(f"{n + 1} de {min(70, len(links))} fichas lidas")
    return saida, None


def completa_chaves(l, guardados, anota):
    """A lista do Chaves na Mão omite data, taxas e descrição de boa parte; a ficha traz. Só lê as que podem caber."""
    faltam = [i for i in l if not motivo_fora(i) and (i["aluguel"] or 0) <= LIMITE]
    agora, feitas = datetime.now(timezone.utc), []
    def parte(itens):
        s = Site("https://www.chavesnamao.com.br")
        for im in itens:
            g = guardados.get(im["url"])
            if not g or agora - datetime.fromisoformat(g["lido"]) > timedelta(days=3):
                try:
                    h = s.abre(im["url"])
                    c = next((x for x in le_chaves(h)[0] if x["id"] == im["id"]), None)
                    g = guardados[im["url"]] = {"lido": agora.isoformat(), "mod": None, "im": c, "sumiu": False}
                except urllib.error.HTTPError as e:
                    if e.code not in (404, 410):
                        continue
                    g = guardados[im["url"]] = {"lido": agora.isoformat(), "mod": None, "im": None, "sumiu": True}
                except OSError:
                    continue
            if g.get("sumiu"):
                im["sumiu"] = True
            elif g.get("im"):
                im.update({k: v for k, v in g["im"].items() if v not in (None, "", []) and k != "aluguel"})
            feitas.append(1)
            anota(f"{len(feitas)} de {len(faltam)} fichas lidas")
    with ThreadPoolExecutor(3) as ex:
        list(ex.map(parte, [faltam[k::3] for k in range(3)]))


def completa_rentola(l, guardados):
    """A lista do Rentola traz uma foto e nenhum texto; a ficha traz tudo. Só lê as que podem caber."""
    s = Site("https://rentola.com.br")
    for im in l:
        if motivo_fora(im) or (im["aluguel"] or 0) > LIMITE or idade(im)["faixa"] == "antigo":
            continue
        g = guardados.get(im["url"])
        if not g:
            try:
                h = s.abre(im["url"])
            except OSError:
                continue
            o = next((o for o in blocos_ld(h) if o.get("@type") == "RealEstateListing"), {})
            ft = o.get("image") or []
            g = guardados[im["url"]] = {"lido": datetime.now(timezone.utc).isoformat(), "mod": None, "desc": o.get("description") or "", "fotos": ([ft] if isinstance(ft, str) else ft)[:25]}
        c = novo("x", "x", "x", descricao=g["desc"])
        im.update(descricao=c["descricao"], fotos=g["fotos"] or im["fotos"], mobiliado=c["mobiliado"], pet=c["pet"])


def coleta(progresso, guardados, pronta=lambda: None, so=None):
    """Consulta todas as fontes ao mesmo tempo; cada site recebe um pedido por vez."""
    fontes = {"Chaves na Mão": lambda a: de_chaves(a, guardados), "Loft": de_loft, "Rentola": lambda a: de_rentola(a, guardados), **{n: (lambda a, n=n: de_local(n, a, guardados)) for n in LOCAIS}}
    def uma(par):
        nome, f = par
        r = progresso[nome] = {"estado": "lendo", "texto": "consultando", "itens": None}
        try:
            l, total = f(lambda t: r.update(texto=t))
            motivos, ficam = {}, []
            for i in l:
                m = motivo_fora(i)
                if m:
                    motivos[m] = motivos.get(m, 0) + 1
                else:
                    ficam.append(i)
            r.update(estado="ok", itens=ficam, lidos=len(l), total=total, fora=motivos, texto=f"{len(ficam)} imóveis")
        except Recusado as e:
            r.update(estado="recusado", texto=str(e))
        except Exception as e:
            r.update(estado="falhou", texto="não respondeu" if isinstance(e, OSError) else f"mudou de formato ({type(e).__name__})")
        pronta()
        return nome
    with ThreadPoolExecutor(8) as ex:
        list(ex.map(uma, [x for x in fontes.items() if not so or x[0] in so]))
    return progresso


def disponivel(url):
    """True, False ou None quando não dá para saber."""
    p = urlsplit(url)
    try:
        t = Site(f"{p.scheme}://{p.netloc}").abre(url)
    except urllib.error.HTTPError as e:
        return False if e.code in (404, 410) else None
    except (Recusado, OSError):
        return None
    return False if re.search(r"(im[oó]vel|an[uú]ncio)[^<.]{0,30}(indispon[ií]vel|n[aã]o (est[aá] )?(mais )?dispon[ií]vel|expirad|removido|inativ|j[aá] (foi )?alugad)", texto_de(t)[:6000], re.I) else True


_RETOQUE = {"Quartos": "quartos", "Banheiros": "banheiros", "Vagas": "vagas", "Vagas na garagem": "vagas", "Suítes": "suites"}


def afina_portal(h, t, im, agora=None):
    """Detalhes que só as fichas do Zap, Viva Real e OLX trazem: rótulos, 'Isento', idade do anúncio e a galeria inteira."""
    agora = agora or datetime.now(timezone.utc)
    for nome, campo in _RETOQUE.items():
        m = re.search(rf"\|{nome}\|(\d{{1,2}})\|", t)
        if m:
            im[campo] = int(m[1])
    for nome, campo in (("Condomínio", "condominio"), ("IPTU", "iptu")):
        m = re.search(rf"\|Valores\|.{{0,160}}?\|{nome}\|\s*(Isento|Não informado)", t, re.I)
        if m:
            im[campo] = 0 if m[1].lower() == "isento" else None
    passo = {"hora": 0, "minuto": 0, "dia": 1, "semana": 7, "mes": 30, "ano": 365}
    for verbo, campo in (("publicad[oa]", "publicado"), ("atualizad[oa]", "atualizado")):
        m = re.search(rf"{verbo} há\s*\|?\s*(\d+|uma?)\s*(hora|minuto|dia|semana|m[eê]s|ano)", t, re.I)
        if m and not im[campo]:
            n = int(m[1]) if m[1].isdigit() else 1
            im[campo] = (agora - timedelta(days=n * passo[simples(m[2])])).date().isoformat()
    limpo = html.unescape(h)
    if not im["publicado"]:
        m = re.search(r'"(?:origListTime|listTime)"\s*:\s*"?(\d{10}|\d{4}-\d\d-\d\d)', limpo)
        if m:
            im["publicado"] = datetime.fromtimestamp(int(m[1]), timezone.utc).date().isoformat() if m[1].isdigit() else m[1]
    olx = re.findall(r'"original"\s*:\s*"(https://img\.olx\.com\.br/images/\d+/\d+\.jpg)"', limpo)
    zap = re.findall(r'https://resizedimgs\.(?:zapimoveis\.com\.br|vivareal\.com)/img/vr-listing/([\w-]{20,})/([^/"\'\s?{}]+\.\w+)\?action=([\w-]+)&dimension=(\d+)x(\d+)', limpo)
    if olx:
        im["fotos"] = list(dict.fromkeys(olx))[:25]
    elif zap:
        melhor = {}
        for i, nome, modo, l, a in zap:  # o nome do arquivo descreve o imóvel; os parecidos têm outro nome
            if nome == zap[0][1] and int(l) > melhor.get(i, (0,))[0]:
                melhor[i] = (int(l), f"https://resizedimgs.zapimoveis.com.br/img/vr-listing/{i}/{nome}?action={modo}&dimension={l}x{a}")
        if len(melhor) > len(im["fotos"]) or len(im["fotos"]) < 2:
            im["fotos"] = [u for _, u in melhor.values()][:25]
    return im
