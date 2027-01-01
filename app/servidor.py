"""Dados e API local do Meu Aluguel. Só responde a este computador (127.0.0.1)."""
import hashlib
import json
import os
import re
import sys
import threading
import time
import uuid
from datetime import datetime, timedelta, timezone
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import urlsplit

import comercio
import fontes
import regras

PROGRAMA = Path(__file__).resolve().parent
PASTA = Path(os.environ.get("ALUGUEL_DADOS") or PROGRAMA.parent / "dados")
PORTA = int(os.environ.get("ALUGUEL_PORTA") or 8772)
URL = f"http://127.0.0.1:{PORTA}/"
ARQUIVOS = {"/": ("index.html", "text/html"), "/app.js": ("app.js", "text/javascript"), "/app.css": ("app.css", "text/css"), "/leaflet.js": ("leaflet/leaflet.js", "text/javascript"), "/leaflet.css": ("leaflet/leaflet.css", "text/css")}
CSP = "default-src 'none'; script-src 'self'; style-src 'self' 'unsafe-inline'; img-src 'self' https: data:; connect-src 'self'; base-uri 'none'; form-action 'none'; frame-ancestors 'none'"
VAZIO = {"favoritos": {}, "ocultos": [], "visitas": [], "guardados": [], "ajustes": {}, "limite": regras.LIMITE}
TRAVA = threading.RLock()
COMERCIO = {"mapa": None, "em": None, "rodando": False, "tentou": 0.0, "falhou": False, "ligado": True}
COLETA = {"rodando": False, "fontes": {}, "inicio": None}
ler_copiado = lambda: ""
abrir_portal = abrir_arquivo = lambda x: False  # a janela do app liga estas duas


def le(nome, padrao):
    try:
        return {**padrao, **json.loads((PASTA / nome).read_text("utf-8"))}
    except FileNotFoundError:
        return json.loads(json.dumps(padrao))


def grava(nome, dados):
    """Troca o arquivo de uma vez e guarda a versão anterior do estado."""
    PASTA.mkdir(parents=True, exist_ok=True)
    alvo, tmp = PASTA / nome, PASTA / f"{nome}.{threading.get_ident()}.tmp"
    tmp.write_text(json.dumps(dados, ensure_ascii=False, indent=1), "utf-8")
    if nome == "estado.json" and alvo.exists():
        (PASTA / "estado-anterior.json").write_bytes(alvo.read_bytes())
    tmp.replace(alvo)


def estado():
    return le("estado.json", VAZIO)


def imoveis():
    return le("imoveis.json", {"em": None, "fontes": {}})


def ponto(im):
    """Sem coordenada, espalha em volta do centro do bairro e avisa que é só o bairro."""
    if im.get("lat") is None and im.get("bairro") in regras.BAIRROS:
        a, b = regras.BAIRROS[im["bairro"]]
        h = hashlib.sha256(im["id"].encode()).digest()
        im.update(lat=a + (h[0] - 128) / 30000, lon=b + (h[1] - 128) / 30000, so_bairro=True)


def sem_ponto_generico(lista):
    """Muitos anúncios no mesmíssimo ponto é o centro do bairro, não um endereço: melhor tratar como sem local."""
    k = lambda i: (round(i["lat"], 5), round(i["lon"], 5)) if i.get("lat") is not None and i.get("lon") is not None else None
    conta = {}
    for i in lista:
        if not re.search(r"\b(rua|r\.|av\.?|avenida|travessa|alameda|rodovia)\s", (i.get("endereco") or "") + " ", re.I):
            conta[k(i)] = conta.get(k(i), 0) + 1
    for i in lista:
        if k(i) and conta.get(k(i), 0) >= 5:
            i.update(lat=None, lon=None, aproximado=True)


def comercio_perto():
    """Mapa do comércio, renovado a cada 30 dias em segundo plano. Se a renovação falhar, vale o anterior."""
    c = COMERCIO
    with TRAVA:
        if c["mapa"] is None and not c["rodando"]:
            try:
                d = le("comercio.json", {"em": None})
                if d["em"]:
                    c.update(mapa=comercio.Mapa(d), em=d["em"])
            except (ValueError, KeyError, TypeError, IndexError):
                pass
        velho = not c["em"] or datetime.now(timezone.utc) - datetime.fromisoformat(c["em"]) > timedelta(days=30)
        if velho and c["ligado"] and not c["rodando"] and time.time() - c["tentou"] > 300:
            c.update(rodando=True, tentou=time.time())
            threading.Thread(target=_busca_comercio, daemon=True).start()
    return c["mapa"]


def _busca_comercio():
    try:
        d = comercio.busca()
        m = comercio.Mapa(d)
        PASTA.mkdir(parents=True, exist_ok=True)
        tmp = PASTA / "comercio.json.tmp"
        tmp.write_text(json.dumps(d, ensure_ascii=False), "utf-8")
        tmp.replace(PASTA / "comercio.json")
        COMERCIO.update(mapa=m, em=d["em"], falhou=False)
    except Exception:  # sem o comércio o resto do app continua funcionando
        COMERCIO["falhou"] = True
    finally:
        COMERCIO["rodando"] = False


def painel():
    with TRAVA:
        e, c = estado(), imoveis()
    mapa = comercio_perto()
    todos = [i for f in c["fontes"].values() for i in f.get("itens") or []] + e["guardados"]
    sem_ponto_generico(todos + [f["im"] for f in e["favoritos"].values()])
    grupos, favs, ocultos, vistos = regras.agrupa(todos), e["favoritos"], set(e["ocultos"]), set()
    for g in grupos:
        ids = [g["id"]] + [o["id"] for o in g["outros"]]
        g["chave"] = next((i for i in ids if i in favs), next((i for i in ids if i in e["ajustes"]), g["id"]))
        vistos.add(g["chave"])
        g["oculto"] = any(i in ocultos for i in ids)
    for k, f in favs.items():  # favorito que saiu dos sites continua na lista, com aviso
        if k not in vistos:
            grupos.append({"outros": [], "frases": [], **f["im"], "chave": k, "saiu": True, "oculto": False})
    for g in grupos:
        g.update({k: v for k, v in e["ajustes"].get(g["chave"], {}).items() if v is not None})
        g["favorito"], g["nota"] = g["chave"] in favs, favs.get(g["chave"], {}).get("nota", "")
        g["de"] = favs.get(g["chave"], {}).get("de")
        g["disponivel"] = favs.get(g["chave"], {}).get("disponivel")
        g["custo"], g["idade"] = regras.custo(g, e["limite"]), regras.idade(g)
        ponto(g)
        g["perto"] = mapa.de(g["lat"], g["lon"]) if mapa and g.get("lat") is not None and not g.get("so_bairro") else None
    return {"imoveis": grupos, "visitas": e["visitas"], "limite": e["limite"], "em": c["em"], "comercio": {"pronto": bool(mapa), "buscando": COMERCIO["rodando"], "falhou": COMERCIO["falhou"], "em": COMERCIO["em"]},
            "fontes": {n: {k: v for k, v in f.items() if k != "itens"} | {"itens": len(f.get("itens") or [])} for n, f in c["fontes"].items()}, "coleta": andamento()}


def andamento():
    return {"rodando": COLETA["rodando"], "fontes": {n: {"estado": f["estado"], "texto": f["texto"]} for n, f in list(COLETA["fontes"].items())}}


def atualiza():
    with TRAVA:
        if COLETA["rodando"]:
            return False
        COLETA.update(rodando=True, fontes={}, inicio=time.time())
    threading.Thread(target=_coleta, daemon=True).start()
    return True


def _coleta():
    try:
        cache = le("fichas.json", {"fichas": {}})["fichas"]
    except ValueError:
        cache = {}
    def salva():
        """Junta o que já chegou. Site que falhou mantém a lista da última vez."""
        with TRAVA:
            try:
                c = imoveis()
            except ValueError:
                c = {"em": None, "fontes": {}}
            for n, f in list(COLETA["fontes"].items()):
                if f["estado"] == "ok" and not f.get("salvo"):
                    c["fontes"][n] = {k: v for k, v in f.items()} | {"em": datetime.now(timezone.utc).isoformat()}
                    f["salvo"] = True
                elif f["estado"] in ("falhou", "recusado"):
                    c["fontes"][n] = {"itens": [], **c["fontes"].get(n, {}), "estado": f["estado"], "texto": f["texto"]}
            c["em"] = datetime.now(timezone.utc).isoformat()
            grava("imoveis.json", c)
    try:
        fontes.coleta(COLETA["fontes"], cache, salva)
        corte = datetime.now(timezone.utc) - timedelta(days=15)
        grava("fichas.json", {"fichas": {u: g for u, g in cache.items() if datetime.fromisoformat(g["lido"]) > corte}})
        _guarda_conhecidos()
        _confere_favoritos()
    finally:
        COLETA["rodando"] = False


def _guarda_conhecidos():
    """Lembra os imóveis já vistos, para reconhecer uma escolha mesmo se o anúncio sair do site."""
    antes = le("conhecidos.json", {"imoveis": {}})["imoveis"]
    agora = {regras.codigo(i["chave"]): {a: b for a, b in i.items() if a not in FORA} for i in painel()["imoveis"]}
    grava("conhecidos.json", {"imoveis": dict(list({**antes, **agora}.items())[-1500:])})


def _confere_favoritos():
    """Abre o anúncio dos favoritos que saíram da coleta para saber se foram retirados."""
    ativos = {i["id"] for f in imoveis()["fontes"].values() for i in f.get("itens") or []}
    for k, f in list(estado()["favoritos"].items()):
        u = f["im"].get("url") or ""
        r = True if k in ativos else fontes.disponivel(u) if u.startswith("https://") else None
        with TRAVA:
            e = estado()
            if k in e["favoritos"]:
                e["favoritos"][k]["disponivel"] = r
                grava("estado.json", e)


def guarda_pagina(url, h):
    """Guarda a ficha que a pessoa abriu na janela dos portais. Devolve (imóvel, aviso)."""
    p = urlsplit(url)
    if p.scheme != "https" or not p.hostname:
        return None, "Abra primeiro a página de um imóvel."
    t = fontes.texto_de(h)
    if len(t) < 6000 and fontes.DESAFIO.search(h):
        return None, "O site ainda está pedindo verificação. Conclua a verificação e tente de novo."
    dominio = p.hostname.removeprefix("www.")
    nome = {"zapimoveis.com.br": "Zap Imóveis", "vivareal.com.br": "Viva Real", "olx.com.br": "OLX", "imovelweb.com.br": "Imovelweb", "wimoveis.com.br": "Wimoveis", "casamineira.com.br": "Casa Mineira", "quintoandar.com.br": "QuintoAndar"}.get(".".join(dominio.split(".")[-3:]), dominio)
    limpa = url.split("#")[0].split("?")[0] if re.search(r"\d{5,}", p.path) else url.split("#")[0]
    im = fontes.le_pagina(h, limpa, nome, hashlib.sha256(limpa.encode()).hexdigest()[:12])
    fontes.afina_portal(h, t, im)
    im["descricao"] = re.sub(r"\s*<br\s*/?>", "\n", im["descricao"], flags=re.I).strip()
    lista = r"\W*([\d.]+ (im[oó]ve|apartament|casa|flat|kitnet|result)|(im[oó]veis|casas|apartamentos|flats|kitnets)\b)"
    titulos = [im["titulo"]] + [re.sub(r"<[^>]+>", " ", x).strip() for x in re.findall(r"<h1\b[^>]*>(.*?)</h1>", h, re.S | re.I)[:4]]
    if any(re.match(lista, fontes.html.unescape(x), re.I) for x in titulos) or (len(re.findall(r"/m[eê]s", t)) > 14 and not im["quartos"] and not im["area"]):
        return None, "Esta página é uma lista. Abra a ficha de um imóvel e clique em Guardar de novo."
    if not (im["aluguel"] or im["quartos"] or im["area"]):
        return None, "Não encontrei valor, quartos nem área nesta página. Abra a ficha de um imóvel. Se for mesmo um anúncio, use Guardar pelo link, na aba Outros portais."
    return guarda(im), None


def guarda(im):
    im.update(manual=True, guardado=datetime.now(timezone.utc).isoformat())
    with TRAVA:
        e = estado()
        e["guardados"] = [i for i in e["guardados"] if i["id"] != im["id"]] + [im]
        e["favoritos"].setdefault(im["id"], {"em": im["guardado"], "nota": ""})["im"] = im
        grava("estado.json", e)
    return im


def le_escolhas(texto):
    """Mensagem da página compartilhada → imóveis e recados. Cada um vem com um código entre colchetes."""
    p, enviados, saida, vistos = painel()["imoveis"], le("conhecidos.json", {"imoveis": {}})["imoveis"], [], set()
    mapa = {regras.codigo(x): i for i in p for x in [i["chave"], i["id"]] + [o["id"] for o in i["outros"]]}
    achados = list(re.finditer(r"\[([0-9a-f]{6})\]", texto))
    for n, m in enumerate(achados):
        c = m[1]
        if c in vistos:
            continue
        vistos.add(c)
        r = re.match(r"\s*Recado: ([^\n]*)", texto[m.end():achados[n + 1].start() if n + 1 < len(achados) else None])
        i = mapa.get(c) or enviados.get(c)
        saida.append({"codigo": c, "recado": r[1].strip()[:300] if r else "", "chave": i and i["chave"], "titulo": i and i["titulo"], "foto": next(iter(i.get("fotos") or []), None) if i else None, "favorito": bool(i and i.get("favorito")), "saiu": bool(i and (c not in mapa or i.get("saiu")))})
    return saida


def aceita_escolhas(itens):
    with TRAVA:
        e, p, enviados = estado(), {i["chave"]: i for i in painel()["imoveis"]}, le("conhecidos.json", {"imoveis": {}})["imoveis"]
        enviados = {i["chave"]: i for i in enviados.values()}
        for x in itens:
            k = x["chave"]
            im = p.get(k) or enviados.get(k)
            if not im:
                continue
            f = e["favoritos"].setdefault(k, {"em": datetime.now(timezone.utc).isoformat(), "nota": "", "im": {a: b for a, b in im.items() if a not in FORA}})
            f["de"] = "mãe"
            r = str(x.get("recado") or "")[:300]
            if r and r not in f["nota"]:
                f["nota"] = (f["nota"] + "\n" if f["nota"] else "") + "Mãe: " + r
            e["ocultos"] = [o for o in e["ocultos"] if o != k]
        grava("estado.json", e)


def horarios(chaves, janelas, agora=None):
    """Divide os horários livres entre os imóveis, sem oferecer o mesmo a duas pessoas. Até 3 opções para cada um."""
    agora = agora or datetime.now(timezone.utc).replace(tzinfo=None) - timedelta(hours=3)
    e = estado()
    ocupados = [datetime.fromisoformat(o) for v in e["visitas"] if v["chave"] not in chaves or v["situacao"] == "confirmada" for o in ([v["inicio"]] if v["situacao"] == "confirmada" else v["opcoes"] if v["situacao"] == "proposta" else []) if o]
    livres = []
    for j in janelas[:20]:
        try:
            a, b = (datetime.fromisoformat(f"{j['dia']}T{j[x]}") for x in ("de", "ate"))
        except (ValueError, KeyError, TypeError):
            raise ValueError("Confira os dias e horários")
        if b <= a:
            raise ValueError("O fim precisa ser depois do começo")
        while a + timedelta(minutes=45) <= b:
            if a > agora + timedelta(hours=2) and all(abs(a - o) >= timedelta(hours=1) for o in ocupados + livres):
                livres.append(a)
            a += timedelta(hours=1)
    livres.sort()
    n = len(chaves)
    return {k: [x.strftime("%Y-%m-%dT%H:%M") for x in livres[i::n][:3]] for i, k in enumerate(chaves)}


FORA = ("custo", "idade", "favorito", "nota", "oculto", "outros", "disponivel", "perto", "de")
CAMPOS = {"titulo": str, "bairro": str, "endereco": str, "tipo": str, "descricao": str, "anunciante": str, "whatsapp": str, "aluguel": float, "condominio": float, "iptu": float, "quartos": int, "banheiros": int, "vagas": int, "area": float}


def acao(d):
    t, k = d.get("tipo"), d.get("chave")
    if t == "link":
        u = str(d.get("url") or "").strip()
        if urlsplit(u).scheme != "https" or not urlsplit(u).hostname:
            raise ValueError("Cole um endereço que comece com https://")
        return {"chave": guarda(fontes.novo(urlsplit(u).hostname.removeprefix("www."), hashlib.sha256(u.encode()).hexdigest()[:12], u, titulo="Imóvel guardado pelo link"))["id"]}
    if t == "escolhas":
        return {"itens": le_escolhas(str(d.get("texto") or ""))}
    if t == "aceita":
        aceita_escolhas(d["itens"])
        return {}
    if t == "horarios":
        return {"opcoes": horarios([str(x) for x in d["chaves"]][:60], d["janelas"])}
    with TRAVA:
        e = estado()
        if t == "favorito":
            if k in e["favoritos"]:
                del e["favoritos"][k]
            else:
                im = next((i for i in painel()["imoveis"] if i["chave"] == k), None)
                if not im:
                    raise ValueError("Imóvel não encontrado")
                e["favoritos"][k] = {"em": datetime.now(timezone.utc).isoformat(), "nota": "", "im": {x: v for x, v in im.items() if x not in FORA}}
        elif t == "oculto":
            e["ocultos"] = [i for i in e["ocultos"] if i != k] if k in e["ocultos"] else e["ocultos"] + [k]
        elif t == "mostrar_ocultos":
            e["ocultos"] = []
        elif t == "nota" and k in e["favoritos"]:
            e["favoritos"][k]["nota"] = str(d.get("nota") or "")[:4000]
        elif t == "ajuste":
            a = {}
            for c, tipo in CAMPOS.items():
                v = (d.get("valores") or {}).get(c)
                if v in (None, ""):
                    continue
                v = str(v).strip()[:4000] if tipo is str else regras.dinheiro(v)
                if v is None:
                    raise ValueError(f"Confira o campo {c}")
                a[c] = int(v) if tipo is int else v
            if a.get("bairro") and a["bairro"] not in regras.BAIRROS:
                raise ValueError("Bairro inválido")
            if "iptu" in a:
                a["iptu_periodo"] = "mes"
            a["confirmado"] = bool(d.get("confirmado"))
            e["ajustes"][k] = a
        elif t == "remover":
            e["guardados"] = [i for i in e["guardados"] if i["id"] != k]
            e["favoritos"].pop(k, None)
            e["ajustes"].pop(k, None)
        elif t == "visita":
            v = d["visita"]
            ok = lambda x: isinstance(x, str) and re.fullmatch(r"\d{4}-\d\d-\d\dT\d\d:\d\d", x) and datetime.fromisoformat(x)
            ops = [x for x in v.get("opcoes") or [] if ok(x)][:5]
            if v.get("situacao") not in ("proposta", "confirmada", "feita", "cancelada"):
                raise ValueError("Situação inválida")
            if v["situacao"] == "confirmada" and not ok(v.get("inicio")):
                raise ValueError("Escolha o dia e a hora da visita")
            n = {"id": v.get("id") or uuid.uuid4().hex, "chave": str(v["chave"]), "titulo": str(v.get("titulo") or "")[:200], "situacao": v["situacao"], "opcoes": ops, "inicio": v.get("inicio") if ok(v.get("inicio")) else None,
                 "local": str(v.get("local") or "")[:300], "contato": str(v.get("contato") or "")[:200], "notas": str(v.get("notas") or "")[:4000], "enviada": str(v["enviada"])[:40] if v.get("enviada") else None, "fila": bool(v.get("fila")), "feitos": [int(x) for x in v.get("feitos") or [] if str(x).isdigit()][:40]}
            e["visitas"] = [x for x in e["visitas"] if x["id"] != n["id"]] + [n]
            grava("estado.json", e)
            return {"id": n["id"]}
        elif t == "visita_apagar":
            e["visitas"] = [x for x in e["visitas"] if x["id"] != d.get("id")]
        elif t == "limite":
            v = regras.dinheiro(d.get("valor"))
            if not v or not 300 <= v <= 50000:
                raise ValueError("Informe um valor entre R$ 300 e R$ 50.000")
            e["limite"] = round(v)
        else:
            raise ValueError("Pedido desconhecido")
        grava("estado.json", e)
    return {}


def agenda(vid):
    """Arquivo de calendário da visita, com lembrete de 1 hora. Natal fica 3 horas atrás do UTC, sem horário de verão."""
    v = next((x for x in estado()["visitas"] if x["id"] == vid), None)
    if not v or not v["inicio"]:
        raise ValueError("Confirme o dia e a hora antes")
    im = next((i for i in painel()["imoveis"] if i["chave"] == v["chave"]), {})
    i = datetime.fromisoformat(v["inicio"]) + timedelta(hours=3)
    f = lambda d: d.strftime("%Y%m%dT%H%M%SZ")
    x = lambda s: str(s).replace("\\", "\\\\").replace(";", "\\;").replace(",", "\\,").replace("\r", "").replace("\n", "\\n")
    linhas = ["BEGIN:VCALENDAR", "VERSION:2.0", "PRODID:-//Meu Aluguel//PT-BR", "BEGIN:VEVENT", f"UID:{v['id']}@meu-aluguel", f"DTSTAMP:{f(datetime.now(timezone.utc))}", f"DTSTART:{f(i)}", f"DTEND:{f(i + timedelta(minutes=45))}",
              "SUMMARY:" + x("Visita: " + (v["titulo"] or im.get("titulo") or "imóvel")), "LOCATION:" + x(v["local"] or ", ".join(t for t in (im.get("endereco"), im.get("bairro"), "Natal/RN") if t)),
              "DESCRIPTION:" + x("\n".join(t for t in (f"Contato: {v['contato']}" if v["contato"] else "", im.get("url") or "", v["notas"]) if t)), "BEGIN:VALARM", "TRIGGER:-PT1H", "ACTION:DISPLAY", "DESCRIPTION:Visita ao imóvel", "END:VALARM", "END:VEVENT", "END:VCALENDAR"]
    dobra = []
    for l in linhas:  # o formato pede linhas de até 75 bytes
        while len(l.encode()) > 73:
            n = 73
            while len(l[:n].encode()) > 73:
                n -= 1
            dobra.append(l[:n])
            l = " " + l[n:]
        dobra.append(l)
    (PASTA / "visitas").mkdir(parents=True, exist_ok=True)
    arq = PASTA / "visitas" / f"visita-{v['inicio'][:10]}-{re.sub(r'[^a-zA-Z0-9]', '', v['id'])[:6]}.ics"
    arq.write_bytes(("\r\n".join(dobra) + "\r\n").encode())
    return arq


class Pedido(BaseHTTPRequestHandler):
    def responde(self, codigo, corpo, tipo="application/json"):
        if not isinstance(corpo, bytes):
            corpo = json.dumps(corpo, ensure_ascii=False).encode()
        self.send_response(codigo)
        for k, v in (("Content-Type", tipo + "; charset=utf-8"), ("Content-Length", str(len(corpo))), ("Cache-Control", "no-store"), ("Content-Security-Policy", CSP), ("X-Content-Type-Options", "nosniff"), ("Referrer-Policy", "strict-origin-when-cross-origin")):
            self.send_header(k, v)
        self.end_headers()
        self.wfile.write(corpo)

    def do_GET(self):
        # recusa outros nomes de host, para que um site não leia os dados pelo navegador
        if self.headers.get("Host") != f"127.0.0.1:{PORTA}":
            return self.responde(403, {"erro": "acesso negado"})
        if self.path == "/api/painel":
            try:
                return self.responde(200, painel())
            except (OSError, ValueError) as e:
                return self.responde(500, {"erro": f"Não consegui ler os dados em {PASTA}. Há uma cópia em estado-anterior.json. ({type(e).__name__})"})
        if self.path == "/api/andamento":
            return self.responde(200, andamento())
        if self.path in ARQUIVOS:
            n, t = ARQUIVOS[self.path]
            return self.responde(200, (PROGRAMA / n).read_bytes(), t)
        self.responde(404, {"erro": "não encontrado"})

    def do_POST(self):
        # só a própria página altera dados: outro site não consegue enviar esta origem
        if self.headers.get("Host") != f"127.0.0.1:{PORTA}" or self.headers.get("Origin") != f"http://127.0.0.1:{PORTA}":
            return self.responde(403, {"erro": "acesso negado"})
        tam = self.headers.get("Content-Length", "")
        if not tam.isdigit() or int(tam) > 1_000_000:
            return self.responde(400, {"erro": "pedido inválido"})
        try:
            d = json.loads(self.rfile.read(int(tam)) or b"{}")
            if self.path == "/api/atualizar":
                return self.responde(200, {"comecou": atualiza()})
            if self.path == "/api/acao":
                return self.responde(200, acao(d))
            if self.path == "/api/colar":
                return self.responde(200, {"texto": str(ler_copiado() or "")[:20000]})
            if self.path == "/api/agenda":
                arq = agenda(d.get("id"))
                return self.responde(200, {"arquivo": arq.name, "abriu": bool(abrir_arquivo(str(arq)))})
            if self.path == "/api/portal":
                u = str(d.get("url") or "")
                if urlsplit(u).scheme != "https":
                    raise ValueError("Endereço inválido")
                return self.responde(200, {"abriu": bool(abrir_portal(u))})
        except ValueError as e:
            return self.responde(400, {"erro": str(e)})
        except (KeyError, TypeError, AttributeError):
            return self.responde(400, {"erro": "pedido inválido"})
        except OSError:
            return self.responde(500, {"erro": f"Não consegui gravar em {PASTA}"})
        self.responde(404, {"erro": "não encontrado"})

    def log_message(self, *a):
        pass


class Servidor(ThreadingHTTPServer):
    request_queue_size = 64
    allow_reuse_address = True
    daemon_threads = True


if __name__ == "__main__":
    print("Meu Aluguel em", URL)
    Servidor(("127.0.0.1", PORTA), Pedido).serve_forever()
