"""Noticias de cada club: Google Noticias (automático para los 30) + sitios propios de fuentes.json.
Escribe data/noticias.json = {"actualizado":..., "clubes": {club: [{t,u,fuente,fecha,img}]}}"""
import json, os, re, sys, time, html
import xml.etree.ElementTree as ET
from datetime import datetime, timezone, timedelta
from email.utils import parsedate_to_datetime
from urllib.parse import quote, urljoin
import requests

RAIZ = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
SALIDA = os.path.join(RAIZ, "data", "noticias.json")
DIAS = 7
POR_CLUB = 60
UA = {"User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/131 Safari/537.36",
      "Accept-Language": "es-AR,es;q=0.9"}

# Búsqueda de Google Noticias por club (nombre completo para no mezclar)
GOOGLE = {
 "velez": '("Vélez Sarsfield" OR "Vélez" (Liniers OR Fortín OR "Liga Profesional")) -Nazarena', "boca": '"Boca Juniors"', "river": '"River Plate"',
 "racing": '"Racing Club"', "independiente": '"Independiente" Avellaneda OR "club Independiente"',
 "sanlorenzo": '"San Lorenzo" Almagro OR "San Lorenzo" fútbol', "huracan": '"Huracán" fútbol Parque Patricios OR "club Huracán"',
 "estudiantes": '"Estudiantes de La Plata"', "gimnasia": '"Gimnasia de La Plata" OR "Gimnasia y Esgrima La Plata"',
 "lanus": '"Lanús" fútbol', "banfield": '"Banfield" fútbol', "argentinos": '"Argentinos Juniors"',
 "platense": '"Platense" fútbol', "tigre": '"Club Atlético Tigre" OR "Tigre" Liga Profesional',
 "defensa": '"Defensa y Justicia"', "barracas": '"Barracas Central"', "riestra": '"Deportivo Riestra"',
 "sarmiento": '"Sarmiento de Junín"', "aldosivi": '"Aldosivi"', "newells": '"Newell\'s"',
 "central": '"Rosario Central"', "talleres": '"Talleres de Córdoba"', "belgrano": '"Belgrano de Córdoba"',
 "instituto": '"Instituto de Córdoba"', "union": '"Unión de Santa Fe"', "atucuman": '"Atlético Tucumán"',
 "ccordoba": '"Central Córdoba" Santiago del Estero', "indriv": '"Independiente Rivadavia"',
 "gimmza": '"Gimnasia de Mendoza" OR "Gimnasia y Esgrima de Mendoza"', "estrc": '"Estudiantes de Río Cuarto"',
}


# Palabras que, si aparecen en el título, la nota NO es de ese club
EXCLUIR_LPF = {
 "velez": ["Nazarena", "recital", "concierto", "Don Omar", "gira", "show en"], "independiente": ["Rivadavia", "Chivilcoy", "del Valle", "Medellín", "Santa Fe (Colombia)"],
 "racing": ["Racing de Córdoba", "Montevideo", "Racing (Córdoba)"], "gimnasia": ["Jujuy", "Mendoza", "Chivilcoy", "Concepción del Uruguay"],
 "estudiantes": ["Caseros", "Río Cuarto", "Mérida"], "talleres": ["Remedios de Escalada", "Escalada"],
 "belgrano": ["Zárate", "Sportivo Belgrano", "Villa Ramallo", "Defensores de Belgrano"], "huracan": ["Las Heras", "Tres Arroyos"],
 "sanlorenzo": ["de Alem"], "central": ["Central Córdoba", "Central Norte", "Central Ballester"], "union": ["Sunchales", "Mar del Plata"],
 "boca": ["Boca Unidos"], "tigre": ["Tigres", "Monterrey"],
}


def cargar_clubes(fuentes):
    """LPF (GOOGLE) + clubes.json (ascenso) + clubes que agregó el usuario en fuentes.json."""
    q, x = dict(GOOGLE), {k: list(v) for k, v in EXCLUIR_LPF.items()}
    try:
        for c in json.load(open(os.path.join(RAIZ, "clubes.json"), encoding="utf-8"))["clubes"]:
            q[c["id"]] = c["g"]
            x[c["id"]] = c.get("x", [])
    except Exception as e:
        print("sin clubes.json:", e)
    for c in fuentes.get("clubes", []):
        if c.get("id") and c.get("g"):
            q[c["id"]] = c["g"]
            x[c["id"]] = c.get("x", [])
    return q, x


def fecha_iso(s):
    if not s:
        return None
    try:
        d = parsedate_to_datetime(s)
    except Exception:
        try:
            d = datetime.fromisoformat(s.strip().replace("Z", "+00:00"))
        except Exception:
            return None
    if d.tzinfo is None:
        d = d.replace(tzinfo=timezone.utc)
    return d.astimezone(timezone.utc).isoformat()


def limpiar(t):
    t = html.unescape(re.sub(r"<[^>]+>", "", t or ""))
    return re.sub(r"\s+", " ", t).strip()


def parsear_feed(contenido, fuente_def=""):
    raiz = ET.fromstring(contenido)
    out = []
    ns_atom = "{http://www.w3.org/2005/Atom}"
    nombre_feed = (raiz.findtext("channel/title") or raiz.findtext(ns_atom + "title") or fuente_def or "").strip()
    for it in raiz.iter("item"):
        img = None
        for el in it:
            tag = el.tag.split("}")[-1]
            if tag in ("content", "thumbnail") and el.get("url") and (el.get("medium") in (None, "image") or "image" in (el.get("type") or "image")):
                img = img or el.get("url")
            if tag == "enclosure" and "image" in (el.get("type") or ""):
                img = img or el.get("url")
        if not img:
            m = re.search(r'<img[^>]+src="([^"]+)"', it.findtext("description") or "")
            if m:
                img = m.group(1)
        src = it.find("source")
        out.append({"t": limpiar(it.findtext("title")), "u": (it.findtext("link") or "").strip(),
                    "fuente": (src.text.strip() if src is not None and src.text else nombre_feed),
                    "fecha": fecha_iso(it.findtext("pubDate") or it.findtext("{http://purl.org/dc/elements/1.1/}date")), "img": img})
    for e in raiz.iter(ns_atom + "entry"):
        l = e.find(ns_atom + "link")
        out.append({"t": limpiar(e.findtext(ns_atom + "title")), "u": l.get("href") if l is not None else "",
                    "fuente": nombre_feed, "fecha": fecha_iso(e.findtext(ns_atom + "updated") or e.findtext(ns_atom + "published")), "img": None})
    return [x for x in out if x["t"] and x["u"]]


def google(club, q):
    url = f"https://news.google.com/rss/search?q={quote(q + ' when:7d')}&hl=es-419&gl=AR&ceid=AR:es-419"
    for intento in range(3):  # Google corta si vamos muy rápido (429): esperar y reintentar
        r = requests.get(url, headers=UA, timeout=25)
        if r.status_code != 429:
            break
        time.sleep(20 * (intento + 1))
    r.raise_for_status()
    notas = parsear_feed(r.content)
    for n in notas:  # Google agrega " - Medio" al final del título
        if n["fuente"] and n["t"].endswith(" - " + n["fuente"]):
            n["t"] = n["t"][: -len(n["fuente"]) - 3]
    return notas


def sitio(s):
    url = s["url"]
    r = requests.get(url, headers=UA, timeout=25)
    r.raise_for_status()
    cuerpo = r.content
    if b"<rss" in cuerpo[:600] or b"<feed" in cuerpo[:600] or b"<?xml" in cuerpo[:100]:
        return parsear_feed(cuerpo, s.get("nombre", ""))
    txt = r.text
    cand = re.findall(r'<link[^>]+type="application/(?:rss|atom)\+xml"[^>]*href="([^"]+)"', txt) + \
        re.findall(r'<link[^>]+href="([^"]+)"[^>]*type="application/(?:rss|atom)\+xml"', txt)
    cand = [urljoin(url, c) for c in cand] + [urljoin(url, p) for p in ("/feed", "/rss", "/feed/", "/rss.xml", "/feed.xml")]
    for c in cand:
        try:
            rr = requests.get(c, headers=UA, timeout=20)
            if rr.ok and (b"<rss" in rr.content[:600] or b"<feed" in rr.content[:600]):
                notas = parsear_feed(rr.content, s.get("nombre", ""))
                if notas:
                    return notas
        except Exception:
            continue
    # sin RSS: títulos de la portada con link a notas del mismo sitio
    notas, vistos = [], set()
    dom = re.sub(r"^https?://(www\.)?", "", url).split("/")[0]
    for href, t in re.findall(r'<a[^>]+href="([^"#]+)"[^>]*>(.*?)</a>', txt, re.S):
        t = limpiar(t)
        u = urljoin(url, href)
        if len(t) < 35 or len(t) > 180 or dom not in u or u in vistos:
            continue
        vistos.add(u)
        notas.append({"t": t, "u": u, "fuente": s.get("nombre") or dom, "fecha": datetime.now(timezone.utc).isoformat(), "img": None, "portada": True})
    return notas[:25]


def main():
    fuentes = json.load(open(os.path.join(RAIZ, "fuentes.json"), encoding="utf-8"))
    previo = {}
    try:
        previo = json.load(open(SALIDA, encoding="utf-8")).get("clubes", {})
    except Exception:
        pass
    limite = datetime.now(timezone.utc) - timedelta(days=DIAS)
    clubes, estado = {}, []
    consultas, excluir = cargar_clubes(fuentes)
    for club, q in consultas.items():
        try:
            notas = google(club, q)
            malas = [w.lower() for w in excluir.get(club, [])]
            if malas:
                notas = [n for n in notas if not any(w in n["t"].lower() for w in malas)]
            clubes.setdefault(club, []).extend(notas)
            estado.append((club, "google", "ok"))
        except Exception as e:
            estado.append((club, "google", str(e)[:80]))
        time.sleep(1.2)
    for s in fuentes.get("sitios", []):
        try:
            notas = sitio(s)
            if s.get("solo_si"):
                f = [x.lower() for x in s["solo_si"]]
                notas = [n for n in notas if any(x in n["t"].lower() for x in f)]
            for n in notas:
                n["propio"] = True
                if s.get("nombre"):
                    n["fuente"] = s["nombre"]
            clubes.setdefault(s["club"], []).extend(notas)
            estado.append((s["club"], s["url"], f"ok {len(notas)}"))
        except Exception as e:
            estado.append((s["club"], s["url"], str(e)[:80]))
    salida = {}
    for club in set(clubes) | set(previo):
        vistos, lista = set(), []
        viejos = {n["u"]: n for n in previo.get(club, [])}
        malas = [w.lower() for w in excluir.get(club, [])]
        for n in clubes.get(club, []) + previo.get(club, []):
            if any(w in n["t"].lower() for w in malas):
                continue
            if re.search(r"[\u3040-\u30ff\u4e00-\u9fff\u0400-\u04ff\u0600-\u06ff]", (n.get("fuente") or "") + n["t"]):
                continue  # medios en chino, ruso, árabe, etc.
            clave = re.sub(r"\W+", "", n["t"].lower())[:70]
            if n["u"] in vistos or clave in vistos:
                continue
            vistos.update([n["u"], clave])
            if n.get("portada") and n["u"] in viejos:  # mantener la fecha en que apareció
                n["fecha"] = viejos[n["u"]]["fecha"]
            try:
                if not n["fecha"] or datetime.fromisoformat(n["fecha"]) < limite:
                    continue
            except Exception:
                continue
            lista.append(n)
        lista.sort(key=lambda n: n["fecha"], reverse=True)
        salida[club] = lista[:POR_CLUB]
    os.makedirs(os.path.dirname(SALIDA), exist_ok=True)
    json.dump({"actualizado": datetime.now(timezone.utc).isoformat(), "clubes": salida, "estado": estado},
              open(SALIDA, "w", encoding="utf-8"), ensure_ascii=False, separators=(",", ":"))
    print("noticias:", {k: len(v) for k, v in salida.items()})


if __name__ == "__main__":
    sys.exit(main())
