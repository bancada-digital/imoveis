"""Comércio e serviços perto de cada imóvel, com o tempo a pé pelas ruas. Dados do OpenStreetMap (ODbL)."""
import heapq
import json
import math
import urllib.parse
import urllib.request
from datetime import datetime, timezone

AREA = (-5.915, -35.225, -5.825, -35.150)  # sul, oeste, norte, leste: os dois bairros com folga
SERVICOS = ("https://overpass-api.de/api/interpreter", "https://overpass.private.coffee/api/interpreter")
METROS_MIN = 75  # 4,5 km/h, passo tranquilo
LONGE = 2250  # depois de 30 minutos não interessa
RUAS = "trunk|primary|secondary|tertiary|residential|unclassified|living_street|pedestrian|footway|path|steps|service|cycleway|trunk_link|primary_link|secondary_link|tertiary_link"
TIPOS = {
    "mercado": {"shop": {"supermarket", "wholesale"}},
    "padaria": {"shop": {"bakery", "pastry"}},
    "farmacia": {"amenity": {"pharmacy"}},
    "banco": {"amenity": {"bank", "atm"}, "shop": {"lottery"}},
    "academia": {"leisure": {"fitness_centre"}},
    "comida": {"amenity": {"restaurant", "fast_food", "cafe"}},
    "lojas": {"shop": {"mall", "department_store", "clothes", "variety_store", "hardware", "houseware", "electronics", "shoes", "general", "mobile_phone", "furniture", "books"}},
    "saude": {"amenity": {"clinic", "doctors", "hospital", "dentist"}, "healthcare": {"laboratory", "clinic", "doctor", "hospital"}},
    "onibus": {"highway": {"bus_stop"}},
}


def metros(a, b, c, d):
    return math.hypot((a - c) * 110574, (b - d) * 111320 * math.cos(math.radians(a)))


def tipo_de(t):
    return next((n for n, r in TIPOS.items() if any(t.get(k) in v for k, v in r.items())), None)


def le_resposta(d):
    """Resposta do Overpass → pontos de comércio, esquinas e trechos de rua."""
    pontos, nos, trechos, num = [], [], [], {}
    for e in d.get("elements", []):
        t = e.get("tags") or {}
        if e["type"] == "way" and e.get("geometry") and e.get("nodes") and t.get("highway"):
            if t.get("foot") == "no" or t.get("access") in ("private", "no") and t.get("foot") not in ("yes", "designated"):
                continue
            antes = None
            for i, g in zip(e["nodes"], e["geometry"]):
                if not g:
                    antes = None
                    continue
                if i not in num:
                    num[i] = len(nos)
                    nos.append([round(g["lat"], 6), round(g["lon"], 6)])
                if antes is not None and antes != num[i]:
                    trechos.append([antes, num[i]])
                antes = num[i]
            continue
        n, c = tipo_de(t), e.get("center") or e
        if n and c.get("lat") is not None and not any(k.startswith(("disused", "abandoned")) for k in t):
            pontos.append([n, t.get("name") or t.get("brand") or t.get("operator") or "", round(c["lat"], 6), round(c["lon"], 6)])
    return {"pontos": pontos, "nos": nos, "trechos": trechos}


def busca():
    caixa = ",".join(map(str, AREA))
    filtros = {}
    for r in TIPOS.values():
        for k, v in r.items():
            filtros.setdefault(k, set()).update(v)
    partes = "".join(f'nwr[{k}~"^({"|".join(sorted(v))})$"];' for k, v in sorted(filtros.items()))
    q = f'[out:json][timeout:40][bbox:{caixa}];({partes});out center tags;way[highway~"^({RUAS})$"];out geom;'
    erro = None
    for u in SERVICOS:
        try:
            r = urllib.request.Request(u, urllib.parse.urlencode({"data": q}).encode(), {"User-Agent": "MeuAluguel/1.0"})
            with urllib.request.urlopen(r, timeout=50, context=_ssl()) as x:
                d = le_resposta(json.loads(x.read(60_000_000)))
            if len(d["pontos"]) > 100 and len(d["trechos"]) > 1000:  # resposta pela metade não substitui a boa
                return {"em": datetime.now(timezone.utc).isoformat(), **d}
            erro = ValueError("resposta incompleta")
        except (OSError, ValueError, KeyError, TypeError) as e:
            erro = e
    raise erro


def _ssl():
    import fontes
    return fontes.SEGURO


class Mapa:
    """Distância a pé de qualquer ponto até o lugar mais próximo de cada tipo."""

    def __init__(self, d):
        self.nos, viz = d["nos"], [[] for _ in d["nos"]]
        for a, b in d["trechos"]:
            m = metros(*self.nos[a], *self.nos[b])
            viz[a].append((b, m))
            viz[b].append((a, m))
        self.viz, self.grade = viz, {}
        for i in self._maior():  # ruas soltas do resto da cidade não servem de ponto de partida
            self.grade.setdefault(self._q(*self.nos[i]), []).append(i)
        self.pontos = d["pontos"]
        self.perto = {n: self._espalha(n) for n in TIPOS}

    @staticmethod
    def _q(a, b):
        return int(a * 400), int(b * 400)  # quadros de uns 250 m

    def _maior(self):
        visto, maior = set(), []
        for s in range(len(self.nos)):
            if s in visto:
                continue
            visto.add(s)
            grupo = [s]
            for x in grupo:
                for y, _ in self.viz[x]:
                    if y not in visto:
                        visto.add(y)
                        grupo.append(y)
            if len(grupo) > len(maior):
                maior = grupo
        return maior

    def esquina(self, a, b):
        x, y = self._q(a, b)
        l = [(metros(a, b, *self.nos[i]), i) for p in (-1, 0, 1) for q in (-1, 0, 1) for i in self.grade.get((x + p, y + q), ())]
        m, i = min(l, default=(1e9, None))
        return (m, i) if m <= 250 else (None, None)

    def _espalha(self, tipo):
        fila, melhor = [], {}
        for n, (t, _, a, b) in enumerate(self.pontos):
            if t == tipo:
                m, i = self.esquina(a, b)
                if i is not None:
                    heapq.heappush(fila, (m, i, n))
        while fila:
            m, i, n = heapq.heappop(fila)
            if i in melhor or m > LONGE:
                continue
            melhor[i] = (m, n)
            for j, c in self.viz[i]:
                if j not in melhor:
                    heapq.heappush(fila, (m + c, j, n))
        return melhor

    def de(self, lat, lon):
        """{tipo: {min, nome, lat, lon}} ou None quando o ponto está fora do mapa."""
        m0, i = self.esquina(lat, lon)
        if i is None:
            return None
        r = {}
        for t, melhor in self.perto.items():
            if i in melhor:
                m, n = melhor[i]
                p = self.pontos[n]
                m = max(metros(lat, lon, p[2], p[3]), m + m0)
                r[t] = {"min": max(1, round(m / METROS_MIN)), "nome": p[1], "lat": p[2], "lon": p[3]}
        return r
