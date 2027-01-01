"""Busca imóveis e prepara a página compartilhada (só dados públicos dos anúncios, sem favoritos, notas nem nome).

Uso: lista_compartilhada.py [--sem-busca]. O resultado fica em <dados>/lista compartilhada."""
import json, os, re, shutil, sys, time, urllib.error, urllib.parse, urllib.request
from pathlib import Path
os.environ.setdefault("ALUGUEL_DADOS", str(Path.home() / "Documents" / "Meu Aluguel"))
AQUI = Path(__file__).resolve().parent
sys.path.insert(0, str(AQUI))
import comercio, fontes, regras, servidor as s


def busca_nova():
    """Com o app aberto, quem busca é ele; fechado, busca por aqui. Nunca os dois ao mesmo tempo."""
    try:
        chama = lambda p, d=None: json.load(urllib.request.urlopen(urllib.request.Request(s.URL[:-1] + p, d, {"Origin": s.URL[:-1]}), timeout=10))
        chama("/api/atualizar", b"{}")
        for _ in range(200):
            time.sleep(2)
            if not chama("/api/andamento")["rodando"]:
                return
    except urllib.error.URLError:
        s.COLETA.update(rodando=True, fontes={})
        s._coleta()


if "--sem-busca" not in sys.argv:
    busca_nova()
s.comercio_perto()
while s.COMERCIO["rodando"]:
    time.sleep(.5)
SAI = Path(os.environ.get("LISTA_SAIDA") or s.PASTA / "lista compartilhada")
SAI.mkdir(parents=True, exist_ok=True)
v = [i for i in s.painel()["imoveis"] if not i["oculto"] and i["custo"]["situacao"] != "nao" and (i["idade"]["faixa"] in ("recente", "medio") or i["idade"]["faixa"] == "sem_data" and i["local"])]
v.sort(key=lambda i: i["idade"]["dias"] if i["idade"]["dias"] is not None else 75)
if len(v) < 10:  # busca que falhou não apaga a lista boa que já está no ar
    sys.exit(f"Só {len(v)} imóveis: mantive a página anterior.")
tira = lambda t: re.sub(r"(?:\+?55\s*)?\(?\d{2}\)?[\s.-]*9?[\s.-]*\d{4}[\s.-]*\d{4}\b|\S+@\S+", "", t or "")
lista = []
for i in v:
    c, k = regras.codigo(i["chave"]), i["custo"]
    lista.append({"id": c, "ids": sorted({regras.codigo(x) for x in [i["chave"], i["id"]] + [o["id"] for o in i["outros"]]}), "titulo": tira(i["titulo"]).strip(" -·|")[:110], "bairro": i["bairro"], "endereco": (i["endereco"] or "")[:90], "total": k["total"], "situacao": k["situacao"], "faltam": k["faltam"], "aluguel": i["aluguel"],
        "quartos": i["quartos"], "suites": i["suites"], "banheiros": i["banheiros"], "vagas": i["vagas"], "area": i["area"], "mobiliado": bool(i["mobiliado"]), "pet": bool(i["pet"]), "dias": i["idade"]["dias"],
        "lat": None if i.get("so_bairro") else round(i["lat"], 5), "lon": None if i.get("so_bairro") else round(i["lon"], 5), "aprox": bool(i["aproximado"]),
        "perto": {t: [p["min"], p["nome"]] for t, p in (i["perto"] or {}).items()} or None, "texto": tira(i["descricao"]).strip()[:1100], "site": i["fonte"], "url": i["url"],
        "fotos": [f for f in i["fotos"] if str(f).startswith("https://")][:15]})
(SAI / "imoveis.json").write_text("[\n" + ",\n".join(json.dumps(x, ensure_ascii=False) for x in lista) + "\n]", "utf-8")
(SAI / "sobre.json").write_text(json.dumps([{"em": s.imoveis()["em"]}]), "utf-8")
for n in ("index.html", "estilo.css", "pagina.js", "guarda.js", "app.webmanifest", "icone-180.png", "icone-512.png", "robots.txt"):
    shutil.copy(AQUI / "lista" / n, SAI / n)
for n in ("leaflet.js", "leaflet.css"):
    shutil.copy(AQUI / "leaflet" / n, SAI / n)
print(len(lista), "imóveis na página;", ", ".join(f"{n}: {f['estado']} {len(f.get('itens') or [])}" for n, f in s.imoveis()["fontes"].items()))
