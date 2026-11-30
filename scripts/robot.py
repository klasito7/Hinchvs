"""Robot de Hinchvs.

Lee fuentes.json, baja los videos nuevos de cada canal de YouTube (feed RSS, sin API key)
y su texto (subtítulos de YouTube: primero los que subió el canal, si no los automáticos).
Escribe:
  data/videos.json      índice de videos (lo que lista la app)
  data/textos/<id>.json texto con marcas de tiempo
  data/canales.json     @usuario -> ID de canal (también para los vivos de la pestaña Radio)
  data/estado.json      cómo le fue con cada canal
"""
import json, os, re, subprocess, sys, tempfile, time, glob
import xml.etree.ElementTree as ET
from datetime import datetime, timezone, timedelta

import requests

RAIZ = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
DATA = os.path.join(RAIZ, "data")
TEXTOS = os.path.join(DATA, "textos")
DIAS_GUARDAR = 30          # videos más viejos se borran
POR_CANAL = 6              # últimos N videos de cada canal
MAX_INTENTOS = 8           # reintentos para videos sin subtítulos todavía
IDIOMAS = ["es", "es-419", "es-AR", "es-ES", "es-MX", "es-US"]
UA = {"User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/131 Safari/537.36",
      "Accept-Language": "es-AR,es;q=0.9"}
COOKIES = {"CONSENT": "YES+1", "SOCS": "CAI"}
NS = {"a": "http://www.w3.org/2005/Atom", "yt": "http://www.youtube.com/xml/schemas/2015",
      "media": "http://search.yahoo.com/mrss/"}


def leer(path, defecto):
    try:
        with open(path, encoding="utf-8") as f:
            return json.load(f)
    except Exception:
        return defecto


def escribir(path, obj, compacto=False):
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with open(path, "w", encoding="utf-8") as f:
        if compacto:
            json.dump(obj, f, ensure_ascii=False, separators=(",", ":"))
        else:
            json.dump(obj, f, ensure_ascii=False, indent=1)


def ahora():
    return datetime.now(timezone.utc)


# ---------- canales ----------
def resolver_canal(entrada, cache):
    """'UC…' | '@usuario' | link -> ID de canal UC…"""
    m = re.search(r"(UC[\w-]{22})", entrada)
    if m:
        return m.group(1), None
    m = re.search(r"(@[\w.\-]+)", entrada)
    if not m:
        return None, None
    handle = m.group(1)
    if handle.lower() in cache:
        return cache[handle.lower()]["id"], cache[handle.lower()].get("nombre")
    try:
        r = requests.get(f"https://www.youtube.com/{handle}", headers=UA, cookies=COOKIES, timeout=25)
        html = r.text
        cid = None
        for pat in (r'<link rel="canonical" href="https://www\.youtube\.com/channel/(UC[\w-]{22})"',
                    r'"externalId":"(UC[\w-]{22})"', r'"channelId":"(UC[\w-]{22})"',
                    r'"browseId":"(UC[\w-]{22})"'):
            mm = re.search(pat, html)
            if mm:
                cid = mm.group(1)
                break
        nombre = None
        mm = re.search(r'<meta property="og:title" content="([^"]+)"', html)
        if mm:
            nombre = mm.group(1)
        if not cid:
            cid = ytdlp_canal(handle)
        if cid:
            cache[handle.lower()] = {"id": cid, "nombre": nombre}
            cache[handle] = cache[handle.lower()]
        return cid, nombre
    except Exception as e:
        print("  no pude resolver", handle, e)
        return ytdlp_canal(handle), None


def ytdlp_canal(handle):
    try:
        out = subprocess.run(["yt-dlp", "--flat-playlist", "--playlist-items", "1", "--print", "channel_id",
                              f"https://www.youtube.com/{handle}/videos"], capture_output=True, text=True, timeout=90)
        m = re.search(r"(UC[\w-]{22})", out.stdout)
        return m.group(1) if m else None
    except Exception:
        return None


def feed(cid):
    r = requests.get(f"https://www.youtube.com/feeds/videos.xml?channel_id={cid}", headers=UA, timeout=25)
    r.raise_for_status()
    raiz = ET.fromstring(r.content)
    autor = raiz.findtext("a:author/a:name", default="", namespaces=NS) or raiz.findtext("a:title", default="", namespaces=NS)
    vids = []
    for e in raiz.findall("a:entry", NS):
        vids.append({
            "id": e.findtext("yt:videoId", namespaces=NS),
            "titulo": e.findtext("a:title", default="", namespaces=NS),
            "fecha": e.findtext("a:published", default="", namespaces=NS),
            "canal": autor,
        })
    return vids


# ---------- texto ----------
def texto_api(vid):
    from youtube_transcript_api import YouTubeTranscriptApi
    try:  # versión 1.x
        api = YouTubeTranscriptApi()
        lista = api.list(vid)
    except (AttributeError, TypeError):  # versión vieja
        lista = YouTubeTranscriptApi.list_transcripts(vid)
    tr = None
    for metodo in ("find_manually_created_transcript", "find_generated_transcript", "find_transcript"):
        try:
            tr = getattr(lista, metodo)(IDIOMAS)
            break
        except Exception:
            continue
    if tr is None:
        raise RuntimeError("sin subtítulos en español")
    segs = []
    for s in tr.fetch():
        t = s.start if hasattr(s, "start") else s["start"]
        x = s.text if hasattr(s, "text") else s["text"]
        x = re.sub(r"\s+", " ", x.replace("\n", " ")).strip()
        if x and not re.fullmatch(r"\[[^\]]*\]", x):
            segs.append([round(t, 1), x])
    return segs


def texto_ytdlp(vid):
    with tempfile.TemporaryDirectory() as d:
        subprocess.run(["yt-dlp", "--skip-download", "--write-subs", "--write-auto-subs", "--sub-langs", "es.*,es",
                        "--sub-format", "json3", "-o", os.path.join(d, "%(id)s.%(ext)s"),
                        f"https://www.youtube.com/watch?v={vid}"], capture_output=True, text=True, timeout=180)
        archivos = sorted(glob.glob(os.path.join(d, "*.json3")), key=lambda p: ("orig" not in p, p))
        if not archivos:
            raise RuntimeError("yt-dlp no bajó subtítulos")
        j = leer(archivos[0], {})
        segs = []
        for ev in j.get("events", []):
            x = "".join(s.get("utf8", "") for s in ev.get("segs", []) or []).replace("\n", " ").strip()
            if x:
                segs.append([round(ev.get("tStartMs", 0) / 1000, 1), re.sub(r"\s+", " ", x)])
        if not segs:
            raise RuntimeError("subtítulos vacíos")
        return segs


def mmss(t):
    t = int(t)
    return f"{t//3600}:{t%3600//60:02d}:{t%60:02d}" if t >= 3600 else f"{t//60}:{t%60:02d}"


def texto_gemini(vid):
    """Gemini mira el video directo desde YouTube (no lo bloquean) y lo transcribe por partes de 20 min."""
    key = os.environ.get("GEMINI_API_KEY")
    if not key:
        raise RuntimeError("sin GEMINI_API_KEY")
    segs, parte = [], 1200
    for i in range(8):
        a, z = i * parte, (i + 1) * parte
        body = {"contents": [{"parts": [
            {"fileData": {"fileUri": f"https://www.youtube.com/watch?v={vid}"},
             "videoMetadata": {"startOffset": f"{a}s", "endOffset": f"{z}s", "fps": 0.05}},
            {"text": f"Transcribí TEXTUAL, en español, todo lo que se habla en este fragmento del video (desde {mmss(a)} hasta {mmss(z)}). "
                     "Una línea por frase o grupo corto de frases, con el tiempo ABSOLUTO desde el inicio del video, así:\n[12:34] texto\n"
                     "Sin resúmenes, sin comentarios, sin títulos. Si en este fragmento no se habla o el video ya terminó, respondé solo: FIN"}]}],
            "generationConfig": {"mediaResolution": "MEDIA_RESOLUTION_LOW", "maxOutputTokens": 32000, "temperature": 0.2}}
        txt = None
        for m in ("gemini-flash-latest", "gemini-2.5-flash", "gemini-flash-lite-latest"):
            r = requests.post(f"https://generativelanguage.googleapis.com/v1beta/models/{m}:generateContent",
                              headers={"x-goog-api-key": key}, json=body, timeout=300)
            if r.ok:
                parts = (r.json().get("candidates") or [{}])[0].get("content", {}).get("parts", [])
                txt = "".join(p.get("text", "") for p in parts if not p.get("thought"))
                break
            if r.status_code == 400 and i > 0:
                txt = "FIN"
                break
            if r.status_code not in (429, 404, 503):
                raise RuntimeError(f"gemini {r.status_code}: {r.text[:150]}")
        if txt is None:
            raise RuntimeError("gemini sin cuota")
        antes = len(segs)
        for l in txt.splitlines():
            mm = re.match(r"^\[?(\d{1,2}):(\d{2})(?::(\d{2}))?\]?\s*[-–:]?\s*(.+)$", l.strip())
            if mm and mm.group(4).strip().upper() != "FIN":
                t = int(mm.group(1)) * 3600 + int(mm.group(2)) * 60 + int(mm.group(3)) if mm.group(3) else int(mm.group(1)) * 60 + int(mm.group(2))
                segs.append([t, mm.group(4).strip()])
        if txt.strip().upper() == "FIN" or len(segs) == antes:
            break
        time.sleep(4)
    if not segs:
        raise RuntimeError("gemini no encontró habla")
    return sorted(segs)


def sacar_texto(vid):
    errores = []
    for f in (texto_api, texto_ytdlp, texto_gemini):
        try:
            segs = f(vid)
            if segs:
                return segs, None
        except Exception as e:
            errores.append(f"{f.__name__}: {str(e)[:160]}")
    return None, " | ".join(errores)


# ---------- principal ----------
def main():
    fuentes = leer(os.path.join(RAIZ, "fuentes.json"), {"canales": [], "radios": []})
    indice = leer(os.path.join(DATA, "videos.json"), {"videos": []})
    cache = leer(os.path.join(DATA, "canales.json"), {})
    previos = {v["id"]: v for v in indice.get("videos", [])}
    estado = {"corrida": ahora().isoformat(), "canales": []}
    limite = ahora() - timedelta(days=DIAS_GUARDAR)

    # vivos de YouTube de la pestaña Radio: solo resolver el ID
    for r in fuentes.get("radios", []):
        if r.get("tipo") == "youtube" and str(r.get("canal", "")).startswith("@"):
            resolver_canal(r["canal"], cache)

    vistos = set()
    nuevos_txt = 0
    for c in fuentes.get("canales", []):
        ent = c.get("canal", "")
        cid, nombre = resolver_canal(ent, cache)
        est = {"canal": ent, "club": c.get("club"), "id": cid, "ok": False, "videos": 0, "con_texto": 0, "error": None}
        if not cid:
            est["error"] = "no encontré el canal"
            estado["canales"].append(est)
            print("✗", ent, est["error"])
            continue
        try:
            vids = feed(cid)
        except Exception as e:
            est["error"] = f"feed: {e}"
            estado["canales"].append(est)
            print("✗", ent, est["error"])
            continue
        filtro = [x.lower() for x in c.get("solo_si", [])]
        if filtro:
            vids = [v for v in vids if any(f in v["titulo"].lower() for f in filtro)]
        vids = [v for v in vids if v["fecha"] and datetime.fromisoformat(v["fecha"].replace("Z", "+00:00")) > limite][:POR_CANAL]
        est["ok"] = True
        for v in vids:
            vistos.add(v["id"])
            p = previos.get(v["id"])
            reg = {**(p or {}), **v, "club": c.get("club", "todos")}
            if c.get("nombre"):
                reg["canal"] = c["nombre"]
            ruta = os.path.join(TEXTOS, v["id"] + ".json")
            if os.path.exists(ruta) and (p or {}).get("estado") != "ok":
                segs = leer(ruta, {}).get("segs", [])
                if segs:
                    reg.update(estado="ok", palabras=sum(len(x[1].split()) for x in segs), error=None)
            necesita = not (reg.get("estado") == "ok" and os.path.exists(ruta))
            if necesita and (p or {}).get("intentos", 0) < MAX_INTENTOS:
                segs, err = sacar_texto(v["id"])
                if segs:
                    escribir(ruta, {"id": v["id"], "segs": segs}, compacto=True)
                    reg.update(estado="ok", palabras=sum(len(s[1].split()) for s in segs), error=None)
                    nuevos_txt += 1
                else:
                    reg["intentos"] = (p or {}).get("intentos", 0) + 1
                    edad = ahora() - datetime.fromisoformat(v["fecha"].replace("Z", "+00:00"))
                    reg["estado"] = "pendiente" if reg["intentos"] < MAX_INTENTOS and edad < timedelta(days=3) else "sin_texto"
                    reg["error"] = err
                time.sleep(1.5)
            elif necesita:
                reg["estado"] = "sin_texto"
            previos[v["id"]] = reg
            est["videos"] += 1
            est["con_texto"] += reg.get("estado") == "ok"
        if not nombre and vids:
            nombre = vids[0]["canal"]
        cache.setdefault(cid, {"id": cid, "nombre": nombre})
        estado["canales"].append(est)
        print(f"✓ {ent} -> {cid}: {est['videos']} videos, {est['con_texto']} con texto")

    # guardar lo visto + lo previo que sigue dentro de la ventana
    finales = []
    for vid, v in previos.items():
        try:
            f = datetime.fromisoformat(v["fecha"].replace("Z", "+00:00"))
        except Exception:
            continue
        if f > limite:
            finales.append(v)
        else:
            try:
                os.remove(os.path.join(TEXTOS, vid + ".json"))
            except FileNotFoundError:
                pass
    finales.sort(key=lambda v: v["fecha"], reverse=True)
    escribir(os.path.join(DATA, "videos.json"), {"actualizado": ahora().isoformat(), "videos": finales})
    escribir(os.path.join(DATA, "canales.json"), cache)
    escribir(os.path.join(DATA, "estado.json"), estado)
    print(f"Listo: {len(finales)} videos, {nuevos_txt} textos nuevos")


if __name__ == "__main__":
    sys.exit(main())
