# -*- coding: utf-8 -*-
"""
bot.py - Responde los comandos de Telegram del monitor de precios.

Lo ejecuta el workflow "Bot de Telegram" cada pocos minutos: lee los mensajes nuevos
que le escribiste al bot, responde y los marca como leídos.

Comandos:
  /productos  -> lista todos tus productos (foto, precios internet y tarjeta, meta, enlace)
  /alcanzados -> solo los que ya llegaron a tu meta
  /ayuda      -> lista de comandos

Solo responde a tu chat (el guardado en telegram_chat.json o el Secret TELEGRAM_CHAT_ID).
"""

import os
import json
import time
import urllib.request

import monitor as m

AYUDA = ("🤖 <b>Monitor de precios</b>\n\n"
         "/productos – todos tus productos con precio actual, meta y enlace\n"
         "/alcanzados – solo los que ya llegaron a tu meta\n"
         "/ayuda – esta ayuda\n\n"
         "Para agregar o quitar productos usa la web.")


def api(token, metodo, datos=None):
    url = f"https://api.telegram.org/bot{token}/{metodo}"
    if datos:
        m._post(url, datos)
        return None
    with urllib.request.urlopen(url, timeout=30) as r:
        return json.loads(r.read().decode())


def responder_productos(token, chat, solo_alcanzados=False):
    datos = m.cargar_json(m.ARCH_DATOS, {"productos": {}})
    productos = list(datos.get("productos", {}).values())
    if solo_alcanzados:
        productos = [p for p in productos
                     if p.get("precio_objetivo") and m.mejor_precio(p) is not None
                     and m.mejor_precio(p) <= p["precio_objetivo"]]
    if not productos:
        texto = ("Ningún producto ha llegado a tu meta todavía." if solo_alcanzados
                 else "No tienes productos registrados. Agrégalos desde la web.")
        api(token, "sendMessage", {"chat_id": chat, "text": texto})
        return
    revisado = datos.get("actualizado", "")[:16].replace("T", " ")
    titulo = "✅ Productos en tu meta" if solo_alcanzados else "📋 Tus productos"
    api(token, "sendMessage", {"chat_id": chat, "parse_mode": "HTML",
                               "text": f"<b>{titulo}: {len(productos)}</b>\nÚltima revisión: {revisado}"})
    for p in productos:
        try:
            m.enviar_ficha(token, chat, p)
        except Exception as e:
            print(f"  ! no se pudo enviar {p.get('nombre')}: {e}")
        time.sleep(0.6)   # Telegram limita la velocidad de envío


def main():
    token = os.getenv("TELEGRAM_TOKEN")
    if not token:
        print("Falta el Secret TELEGRAM_TOKEN.")
        return
    mi_chat = m.chat_telegram()
    upd = api(token, "getUpdates").get("result", [])
    if not upd:
        print("Sin mensajes nuevos.")
        return

    # registra el menú de comandos (aparece al escribir "/" en Telegram)
    try:
        api(token, "setMyCommands", {"commands": json.dumps([
            {"command": "productos", "description": "Ver todos mis productos"},
            {"command": "alcanzados", "description": "Productos que llegaron a mi meta"},
            {"command": "ayuda", "description": "Ayuda"}])})
    except Exception:
        pass

    for u in upd:
        msg = u.get("message") or {}
        chat = (msg.get("chat") or {}).get("id")
        texto = (msg.get("text") or "").strip().lower().split("@")[0]
        if not chat or not texto:
            continue
        if mi_chat and str(chat) != str(mi_chat):
            api(token, "sendMessage", {"chat_id": chat, "text": "Este bot es privado."})
            continue
        print(f"Comando: {texto}")
        if texto.startswith("/productos") or texto in ("productos", "lista"):
            responder_productos(token, chat)
        elif texto.startswith("/alcanzados"):
            responder_productos(token, chat, solo_alcanzados=True)
        else:
            api(token, "sendMessage", {"chat_id": chat, "text": AYUDA, "parse_mode": "HTML"})

    # marca como leídos todos los mensajes procesados
    api(token, f"getUpdates?offset={upd[-1]['update_id'] + 1}")


if __name__ == "__main__":
    main()
