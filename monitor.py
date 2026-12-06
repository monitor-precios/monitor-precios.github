# -*- coding: utf-8 -*-
"""
monitor.py  -  Monitor de precios de productos específicos.

Lee productos.json (url + precio_objetivo), consulta el precio actual de cada uno,
guarda el historial en docs/datos.json (que la web muestra) y avisa SOLO cuando el
precio queda en o por debajo del objetivo.

Funciona con Falabella / Sodimac / Tottus (datos de Next.js), con tiendas VTEX
(Plaza Vea, Wong, Metro, Promart, Oechsle…) y con cualquier página que publique
datos estructurados de producto (JSON-LD).

Sin librerías externas (solo Python estándar). Se usa igual en GitHub Actions o en tu PC.

Avisos (configura uno o varios con variables de entorno / GitHub Secrets):
  TELEGRAM_TOKEN + TELEGRAM_CHAT_ID     -> mensaje de Telegram (recomendado)
  NTFY_TOPIC                            -> notificación push con la app ntfy
  CALLMEBOT_PHONE + CALLMEBOT_APIKEY    -> WhatsApp vía CallMeBot

Uso:
  python monitor.py                 revisa precios y avisa
  python monitor.py --probar-aviso  envía un mensaje de prueba por los canales configurados
"""

import os
import re
import sys
import json
import time
import html
import random
import urllib.parse
import urllib.request
from datetime import datetime, timezone, timedelta

BASE = os.path.dirname(os.path.abspath(__file__))
ARCH_PRODUCTOS = os.path.join(BASE, "productos.json")
ARCH_DATOS = os.path.join(BASE, "docs", "datos.json")
ZONA = timezone(timedelta(hours=-5))  # Lima / Bogotá
MAX_HISTORIAL = 730                   # ~2 años de lecturas diarias por producto

CABECERAS = {
    "User-Agent": ("Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
                   "(KHTML, like Gecko) Chrome/131.0 Safari/537.36"),
    "Accept": "text/html,application/xhtml+xml,application/json;q=0.9,*/*;q=0.8",
    "Accept-Language": "es-PE,es;q=0.9",
}


# ============================================================ utilidades
def ahora():
    return datetime.now(ZONA)


def a_numero(valor):
    """'1,299.90' / 'S/ 489.90' / 489.9 / ['489.90'] -> 489.9"""
    if isinstance(valor, list):
        valor = valor[0] if valor else None
    if valor is None:
        return None
    if isinstance(valor, (int, float)):
        return float(valor) if valor > 0 else None
    txt = re.sub(r"[^\d.,]", "", str(valor))
    if not txt:
        return None
    if "," in txt and "." in txt:
        if txt.rfind(",") > txt.rfind("."):            # 1.299,90
            txt = txt.replace(".", "").replace(",", ".")
        else:                                          # 1,299.90
            txt = txt.replace(",", "")
    elif "," in txt:
        partes = txt.split(",")
        txt = txt.replace(",", "") if len(partes[-1]) == 3 else txt.replace(",", ".")
    try:
        n = float(txt)
        return n if n > 0 else None
    except ValueError:
        return None


def descargar(url, intentos=3):
    ultimo = None
    for i in range(intentos):
        try:
            req = urllib.request.Request(url, headers=CABECERAS)
            with urllib.request.urlopen(req, timeout=30) as r:
                return r.read().decode(r.headers.get_content_charset() or "utf-8", "replace")
        except Exception as e:
            ultimo = e
            time.sleep(3 + i * 4)
    raise RuntimeError(f"No se pudo abrir la página ({ultimo})")


def recorrer(obj):
    """Recorre recursivamente dicts/listas."""
    if isinstance(obj, dict):
        yield obj
        for v in obj.values():
            yield from recorrer(v)
    elif isinstance(obj, list):
        for v in obj:
            yield from recorrer(v)


# ============================================================ extractores
def extraer_next_data(pagina, url):
    """Falabella / Sodimac / Tottus: JSON dentro de <script id="__NEXT_DATA__">."""
    m = re.search(r'<script[^>]*id="__NEXT_DATA__"[^>]*>(.*?)</script>', pagina, re.S)
    if not m:
        return None
    datos = json.loads(m.group(1))
    sku = re.findall(r"/(\d{5,})", urllib.parse.urlparse(url).path)
    sku = sku[-1] if sku else None

    candidatos = []  # (prioridad, dict_con_prices)
    nombre = imagen = None
    for d in recorrer(datos):
        if nombre is None and isinstance(d.get("name"), str) and ("variants" in d or "brandName" in d):
            nombre = d["name"]
        if isinstance(d.get("prices"), list) and d["prices"]:
            ids = {str(d.get(k)) for k in ("id", "skuId", "offeringId", "productId")}
            prioridad = 0 if (sku and sku in ids) else 1
            candidatos.append((prioridad, d))
            if imagen is None:
                medias = d.get("medias") or []
                if medias and isinstance(medias[0], dict):
                    imagen = medias[0].get("url")
    if not candidatos:
        return None
    candidatos.sort(key=lambda x: x[0])
    precios = {}
    for p in candidatos[0][1]["prices"]:
        if not isinstance(p, dict):
            continue
        tipo = str(p.get("type") or p.get("label") or "").lower()
        n = a_numero(p.get("price"))
        if n:
            precios[tipo] = n
    if not precios:
        return None
    cmr = next((v for k, v in precios.items() if "cmr" in k), None)
    normal = next((v for k, v in precios.items() if "normal" in k), None)
    otros = [v for k, v in precios.items() if "cmr" not in k and "normal" not in k]
    actual = min(otros) if otros else (normal or cmr)
    if normal and actual and normal <= actual:
        normal = None
    return {"precio": actual, "precio_normal": normal, "precio_tarjeta": cmr,
            "nombre": nombre, "imagen": imagen, "crudos": precios,
            "coincide_sku": candidatos[0][0] == 0, "candidatos": len(candidatos)}


def extraer_vtex(pagina, url):
    """Tiendas VTEX: consulta la API pública de catálogo con el slug de la URL."""
    if "/p" not in urllib.parse.urlparse(url).path:
        return None
    p = urllib.parse.urlparse(url)
    slug = p.path.rstrip("/")
    if not slug.endswith("/p"):
        return None
    slug = slug[:-2].strip("/").split("/")[-1]
    api = f"{p.scheme}://{p.netloc}/api/catalog_system/pub/products/search/{slug}/p"
    try:
        datos = json.loads(descargar(api, intentos=1))
    except Exception:
        return None
    if not datos:
        return None
    prod = datos[0]
    item = (prod.get("items") or [{}])[0]
    oferta = ((item.get("sellers") or [{}])[0]).get("commertialOffer", {})
    actual = a_numero(oferta.get("Price"))
    normal = a_numero(oferta.get("ListPrice"))
    if not actual:
        return None
    imgs = item.get("images") or [{}]
    return {"precio": actual, "precio_normal": normal if normal and normal > actual else None,
            "precio_tarjeta": None, "nombre": prod.get("productName"),
            "imagen": imgs[0].get("imageUrl")}


def extraer_jsonld(pagina, url):
    """Cualquier tienda con datos estructurados schema.org/Product."""
    for bloque in re.findall(r'<script[^>]*application/ld\+json[^>]*>(.*?)</script>', pagina, re.S):
        try:
            datos = json.loads(bloque.strip())
        except Exception:
            continue
        for d in recorrer(datos):
            tipo = d.get("@type")
            if tipo == "Product" or (isinstance(tipo, list) and "Product" in tipo):
                ofertas = d.get("offers") or {}
                if isinstance(ofertas, list):
                    ofertas = ofertas[0] if ofertas else {}
                actual = a_numero(ofertas.get("price") or ofertas.get("lowPrice"))
                if actual:
                    img = d.get("image")
                    if isinstance(img, list):
                        img = img[0] if img else None
                    if isinstance(img, dict):
                        img = img.get("url")
                    return {"precio": actual, "precio_normal": None, "precio_tarjeta": None,
                            "nombre": d.get("name"), "imagen": img}
    return None


def extraer_meta(pagina, url):
    """Último recurso: etiquetas meta product:price:amount."""
    def meta(prop):
        m = re.search(rf'<meta[^>]+(?:property|name)="{re.escape(prop)}"[^>]+content="([^"]*)"', pagina)
        if not m:
            m = re.search(rf'<meta[^>]+content="([^"]*)"[^>]+(?:property|name)="{re.escape(prop)}"', pagina)
        return html.unescape(m.group(1)) if m else None
    actual = a_numero(meta("product:price:amount") or meta("og:price:amount"))
    if not actual:
        return None
    return {"precio": actual, "precio_normal": None, "precio_tarjeta": None,
            "nombre": meta("og:title"), "imagen": meta("og:image")}


def consultar(url):
    pagina = descargar(url)
    for extractor in (extraer_next_data, extraer_vtex, extraer_jsonld, extraer_meta):
        try:
            r = extractor(pagina, url)
        except Exception:
            r = None
        if r and r.get("precio"):
            r["metodo"] = extractor.__name__.replace("extraer_", "")
            return r
    if re.search(r"(captcha|access denied|forbidden|pardon our interruption)", pagina, re.I):
        raise RuntimeError("La tienda bloqueó la consulta (anti-bots)")
    raise RuntimeError("No se encontró el precio en la página (¿agotado o cambió la web?)")


# ============================================================ avisos
def _post(url, datos=None, cabeceras=None):
    cuerpo = urllib.parse.urlencode(datos).encode() if isinstance(datos, dict) else datos
    req = urllib.request.Request(url, data=cuerpo, headers=cabeceras or {})
    with urllib.request.urlopen(req, timeout=20) as r:
        return r.status


ARCH_CHAT = os.path.join(BASE, "telegram_chat.json")
ESTADO = {"telegram": "sin TELEGRAM_TOKEN (falta el Secret)"}


def chat_telegram():
    """Devuelve el chat de Telegram: Secret TELEGRAM_CHAT_ID, el guardado, o lo detecta
    automáticamente con el último mensaje que le escribiste al bot (y lo guarda)."""
    token = os.getenv("TELEGRAM_TOKEN")
    if not token:
        return None
    if os.getenv("TELEGRAM_CHAT_ID"):
        ESTADO["telegram"] = "ok (chat desde Secret)"
        return os.getenv("TELEGRAM_CHAT_ID")
    guardado = cargar_json(ARCH_CHAT, {}).get("chat_id")
    if guardado:
        ESTADO["telegram"] = "ok"
        return str(guardado)
    try:
        with urllib.request.urlopen(f"https://api.telegram.org/bot{token}/getUpdates", timeout=20) as r:
            upd = json.loads(r.read().decode()).get("result", [])
    except Exception as e:
        ESTADO["telegram"] = f"error al consultar Telegram: {e}"
        print(f"  ! No se pudo consultar Telegram: {e}")
        return None
    for u in reversed(upd):
        msg = u.get("message") or u.get("edited_message") or {}
        chat = msg.get("chat", {})
        if chat.get("id"):
            with open(ARCH_CHAT, "w", encoding="utf-8") as fh:
                json.dump({"chat_id": chat["id"], "nombre": chat.get("first_name") or chat.get("title")}, fh)
            ESTADO["telegram"] = "ok (chat detectado ahora)"
            print(f"  ✔ Chat de Telegram detectado y guardado ({chat.get('first_name') or chat['id']})")
            try:
                _post(f"https://api.telegram.org/bot{token}/sendMessage",
                  {"chat_id": chat["id"],
                   "text": "✅ Monitor de precios conectado. Te avisaré aquí cuando un producto baje de tu objetivo."})
            except Exception as e:
                ESTADO["telegram"] = f"chat detectado pero falló el envío: {e}"
            return str(chat["id"])
    ESTADO["telegram"] = f"token válido pero sin mensajes recientes ({len(upd)} updates): escribe al bot"
    print("  ! Telegram: escríbele cualquier mensaje a tu bot y vuelve a ejecutar el workflow.")
    return None


def mejor_precio(reg):
    """El menor entre precio internet y precio con tarjeta."""
    vals = [v for v in (reg.get("precio_actual"), reg.get("precio_tarjeta")) if v]
    return min(vals) if vals else None


def soles(n):
    return "—" if n is None else f"S/ {n:,.2f}"


def ficha_html(reg, encabezado=None):
    """Texto de un producto para Telegram (lo usan /productos y los avisos)."""
    e = html.escape
    lineas = []
    if encabezado:
        lineas += [f"<b>{e(encabezado)}</b>", ""]
    lineas.append(f"🛒 <b>{e(reg.get('nombre') or reg.get('url', ''))}</b>")
    if reg.get("error") and reg.get("precio_actual") is None:
        lineas.append(f"⚠️ {e(reg['error'])}")
    else:
        lineas.append(f"💰 Precio internet: <b>{soles(reg.get('precio_actual'))}</b>")
        if reg.get("precio_tarjeta"):
            lineas.append(f"💳 Con tarjeta: <b>{soles(reg.get('precio_tarjeta'))}</b>")
        if reg.get("precio_normal"):
            lineas.append(f"🏷️ Precio normal: {soles(reg.get('precio_normal'))}")
    meta, mejor = reg.get("precio_objetivo"), mejor_precio(reg)
    if meta:
        if mejor is not None and mejor <= meta:
            lineas.append(f"🎯 Meta: {soles(meta)}  ✅ <b>¡alcanzada!</b>")
        elif mejor is not None:
            lineas.append(f"🎯 Meta: {soles(meta)}  (faltan {soles(mejor - meta)})")
        else:
            lineas.append(f"🎯 Meta: {soles(meta)}")
    if reg.get("minimo"):
        lineas.append(f"📉 Mínimo registrado: {soles(reg['minimo'])}")
    lineas.append(f"🏬 {e(reg.get('tienda', ''))}")
    lineas.append(f'🔗 <a href="{e(reg.get("url", ""), quote=True)}">Ver producto</a>')
    return "\n".join(lineas)


def enviar_ficha(token, chat, reg, encabezado=None):
    """Envía la ficha con foto si hay imagen; si falla la foto, como texto."""
    texto = ficha_html(reg, encabezado)
    base = f"https://api.telegram.org/bot{token}"
    if reg.get("imagen"):
        try:
            _post(f"{base}/sendPhoto", {"chat_id": chat, "photo": reg["imagen"],
                                        "caption": texto[:1024], "parse_mode": "HTML"})
            return
        except Exception as ex:
            print(f"  ! foto no enviada ({ex}), envío texto")
    _post(f"{base}/sendMessage", {"chat_id": chat, "text": texto, "parse_mode": "HTML",
                                  "disable_web_page_preview": "true"})


def avisar(titulo, texto, enlace=None, reg=None):
    enviados = []
    tg_token, tg_chat = os.getenv("TELEGRAM_TOKEN"), chat_telegram()
    if tg_token and tg_chat:
        try:
            if reg:
                enviar_ficha(tg_token, tg_chat, reg, titulo)
            else:
                msg = f"<b>{html.escape(titulo)}</b>\n{html.escape(texto)}" + (
                    f"\n{html.escape(enlace)}" if enlace else "")
                _post(f"https://api.telegram.org/bot{tg_token}/sendMessage",
                      {"chat_id": tg_chat, "text": msg, "parse_mode": "HTML"})
            enviados.append("Telegram")
        except Exception as e:
            print(f"  ! Telegram falló: {e}")

    topic = os.getenv("NTFY_TOPIC")
    if topic:
        try:
            cab = {"Title": titulo.encode("utf-8").decode("latin-1", "ignore"),
                   "Tags": "moneybag", "Priority": "high"}
            if enlace:
                cab["Click"] = enlace
            if reg and reg.get("imagen"):
                cab["Attach"] = reg["imagen"]
            _post(f"https://ntfy.sh/{topic}", texto.encode("utf-8"), cab)
            enviados.append("ntfy")
        except Exception as e:
            print(f"  ! ntfy falló: {e}")

    tel, key = os.getenv("CALLMEBOT_PHONE"), os.getenv("CALLMEBOT_APIKEY")
    if tel and key:
        try:
            msg = f"{titulo}\n{texto}" + (f"\n{enlace}" if enlace else "")
            q = urllib.parse.urlencode({"phone": tel, "text": msg, "apikey": key})
            urllib.request.urlopen(f"https://api.callmebot.com/whatsapp.php?{q}", timeout=30).read()
            enviados.append("WhatsApp")
        except Exception as e:
            print(f"  ! WhatsApp falló: {e}")

    if not enviados:
        print("  (no hay canales de aviso configurados; el aviso solo queda en el log)")
    return enviados


# ============================================================ principal
def cargar_json(ruta, defecto):
    try:
        with open(ruta, encoding="utf-8") as fh:
            return json.load(fh)
    except (FileNotFoundError, json.JSONDecodeError):
        return defecto


def main():
    if "--probar-aviso" in sys.argv:
        canales = avisar("✅ Prueba del monitor de precios",
                         "Si ves esto, los avisos funcionan.")
        print("Enviado por:", ", ".join(canales) or "ninguno")
        return

    if os.getenv("TELEGRAM_TOKEN"):
        chat_telegram()              # la primera vez detecta tu chat y te saluda
    productos = cargar_json(ARCH_PRODUCTOS, [])
    datos = cargar_json(ARCH_DATOS, {"productos": {}})
    previos = datos.get("productos", {})
    nuevos = {}
    hoy = ahora().strftime("%Y-%m-%d")

    for i, p in enumerate(productos):
        url = (p.get("url") or "").split("?")[0].strip()
        if not url:
            continue
        objetivo = a_numero(p.get("precio_objetivo"))
        reg = previos.get(url, {"historial": [], "ultimo_aviso": None, "errores_seguidos": 0})
        reg.update({"url": url, "precio_objetivo": objetivo})
        if p.get("nombre"):
            reg["nombre"] = p["nombre"]
        reg["tienda"] = urllib.parse.urlparse(url).netloc.replace("www.", "")

        if i:
            time.sleep(random.uniform(4, 9))   # pausa amable entre productos
        print(f"- {reg.get('nombre') or url}")
        try:
            r = consultar(url)
        except Exception as e:
            reg["errores_seguidos"] = reg.get("errores_seguidos", 0) + 1
            reg["error"] = str(e)
            print(f"  ✖ {e}")
            if reg["errores_seguidos"] == 3:
                avisar("⚠️ Producto sin leer 3 días",
                       f"{reg.get('nombre') or url}\n{e}", url, reg)
            nuevos[url] = reg
            continue

        reg["errores_seguidos"] = 0
        reg.pop("error", None)
        reg.setdefault("nombre", r.get("nombre"))
        if not reg.get("nombre"):
            reg["nombre"] = r.get("nombre") or url
        if r.get("imagen"):
            reg["imagen"] = r["imagen"]
        precio = round(r["precio"], 2)
        reg.update({"precio_actual": precio, "precio_normal": r.get("precio_normal"),
                    "precio_tarjeta": r.get("precio_tarjeta"), "metodo": r["metodo"],
                    "revisado": ahora().isoformat(timespec="minutes"),
                    "diagnostico": {k: r[k] for k in ("crudos", "coincide_sku", "candidatos") if k in r}})

        tarjeta_p = round(r["precio_tarjeta"], 2) if r.get("precio_tarjeta") else None
        reg["precio_tarjeta"] = tarjeta_p
        hist = reg["historial"]
        punto = {"fecha": hoy, "precio": precio}
        if tarjeta_p:
            punto["tarjeta"] = tarjeta_p
        if hist and hist[-1]["fecha"] == hoy:
            hist[-1] = punto
        else:
            hist.append(punto)
        reg["historial"] = hist[-MAX_HISTORIAL:]
        reg["minimo"] = min(min(h["precio"], h.get("tarjeta") or h["precio"]) for h in reg["historial"])
        mejor = mejor_precio(reg)
        print(f"  internet {soles(precio)}  tarjeta {soles(tarjeta_p)}  meta: {soles(objetivo)}  [{r['metodo']}]")

        # --- aviso: si internet O tarjeta llega a la meta (y otra vez si sigue bajando)
        if objetivo:
            if mejor <= objetivo:
                previo = reg.get("ultimo_aviso")
                if previo is None or mejor < previo:
                    avisar("🔔 ¡Llegó a tu meta de precio!",
                           f"{reg['nombre']}\nInternet: {soles(precio)}  |  Tarjeta: {soles(tarjeta_p)}\n"
                           f"Meta: {soles(objetivo)}", url, reg)
                    reg["ultimo_aviso"] = mejor
            else:
                reg["ultimo_aviso"] = None    # si vuelve a bajar, avisará de nuevo

        nuevos[url] = reg

    datos = {"actualizado": ahora().isoformat(timespec="minutes"), "avisos": ESTADO, "productos": nuevos}
    os.makedirs(os.path.dirname(ARCH_DATOS), exist_ok=True)
    with open(ARCH_DATOS, "w", encoding="utf-8") as fh:
        json.dump(datos, fh, ensure_ascii=False, indent=1)
    print(f"Listo: {len(nuevos)} productos revisados.")


if __name__ == "__main__":
    main()
