# -*- coding: utf-8 -*-
"""
gestionar.py - Agrega, quita o cambia el objetivo de un producto en productos.json
a partir de una solicitud creada desde la web (issue de GitHub con un bloque JSON).

Lo ejecuta el workflow "Gestionar productos". Variables de entorno:
  CUERPO  -> texto del issue
Escribe el resultado (para comentar en el issue) en resultado.txt
"""

import os
import re
import sys
import json
import urllib.parse

BASE = os.path.dirname(os.path.abspath(__file__))
ARCH = os.path.join(BASE, "productos.json")
SALIDA = os.path.join(BASE, "resultado.txt")


def terminar(msg, ok=True):
    with open(SALIDA, "w", encoding="utf-8") as fh:
        fh.write(msg)
    print(msg)
    sys.exit(0 if ok else 1)


def numero(v):
    try:
        n = float(str(v).replace("S/", "").replace(",", "").strip())
        return round(n, 2) if n > 0 else None
    except (TypeError, ValueError):
        return None


def url_valida(u):
    u = (u or "").strip().split("?")[0].split("#")[0]
    p = urllib.parse.urlparse(u)
    return u if p.scheme in ("http", "https") and "." in p.netloc and len(u) < 500 else None


def main():
    cuerpo = os.getenv("CUERPO", "")
    m = re.search(r"```(?:json)?\s*(\{.*?\})\s*```", cuerpo, re.S) or re.search(r"(\{.*\})", cuerpo, re.S)
    if not m:
        terminar("❌ No encontré los datos del producto en la solicitud.", False)
    try:
        sol = json.loads(m.group(1))
    except json.JSONDecodeError:
        terminar("❌ Los datos de la solicitud no tienen un formato válido.", False)

    accion = str(sol.get("accion", "")).lower()
    url = url_valida(sol.get("url"))
    if not url:
        terminar("❌ El enlace no es válido. Debe empezar con https://", False)

    try:
        with open(ARCH, encoding="utf-8") as fh:
            productos = json.load(fh)
    except (FileNotFoundError, json.JSONDecodeError):
        productos = []

    existente = next((p for p in productos if url_valida(p.get("url")) == url), None)

    if accion == "agregar":
        objetivo = numero(sol.get("precio_objetivo"))
        if not objetivo:
            terminar("❌ Falta un precio objetivo válido (mayor a 0).", False)
        nombre = str(sol.get("nombre") or "").strip()[:120]
        if existente:
            existente["precio_objetivo"] = objetivo
            if nombre:
                existente["nombre"] = nombre
            msg = f"✏️ Ese producto ya estaba en la lista; actualicé su objetivo a S/ {objetivo:,.2f}."
        else:
            nuevo = {"url": url, "precio_objetivo": objetivo}
            if nombre:
                nuevo = {"nombre": nombre, **nuevo}
            productos.append(nuevo)
            msg = f"✅ Agregado: {nombre or url}\nObjetivo: S/ {objetivo:,.2f}"

    elif accion == "objetivo":
        objetivo = numero(sol.get("precio_objetivo"))
        if not existente:
            terminar("❌ Ese producto no está en la lista.", False)
        if not objetivo:
            terminar("❌ Falta un precio objetivo válido (mayor a 0).", False)
        existente["precio_objetivo"] = objetivo
        msg = f"✏️ Nuevo objetivo para {existente.get('nombre') or url}: S/ {objetivo:,.2f}"

    elif accion == "quitar":
        if not existente:
            terminar("ℹ️ Ese producto ya no estaba en la lista.")
        productos.remove(existente)
        msg = f"🗑️ Quitado: {existente.get('nombre') or url}"

    else:
        terminar("❌ Acción desconocida.", False)

    with open(ARCH, "w", encoding="utf-8") as fh:
        json.dump(productos, fh, ensure_ascii=False, indent=2)
        fh.write("\n")
    terminar(msg)


if __name__ == "__main__":
    main()
