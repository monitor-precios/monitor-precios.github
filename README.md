# 🏷️ Monitor de precios

Revisa **una vez al día** el precio de los productos que tú elijas y te **avisa solo cuando bajan
de tu precio objetivo**. Guarda el historial y lo muestra en una web (GitHub Pages). Todo gratis.

- `productos.json` → tu lista de productos y el precio objetivo de cada uno
- `monitor.py` → revisa precios, guarda historial y envía avisos
- `docs/index.html` → la web con precios y gráficos
- `.github/workflows/monitor.yml` → lo ejecuta todos los días a las 8:17 a.m. (Lima)

Tiendas: Falabella, Sodimac, Tottus, Plaza Vea, Wong, Metro, Promart, Oechsle y en general
cualquier tienda que publique datos de producto estándar.

---

## 1. Subir a GitHub

1. Crea un repositorio **público** nuevo (ej. `monitor-precios`). Público es necesario para que GitHub Pages sea gratis.
2. Sube todos estos archivos (incluida la carpeta oculta `.github`).

## 2. Activar la web

**Settings → Pages → Build and deployment → Source: Deploy from a branch → Branch: `main` / carpeta `/docs` (si eliges `/ (root)` también funciona: redirige a la web) → Save.**
En un par de minutos estará en `https://TU-USUARIO.github.io/monitor-precios/`.

## 3. Configurar el aviso (elige uno o varios)

Se guardan en **Settings → Secrets and variables → Actions → New repository secret**.

### Telegram (recomendado, gratis y confiable)
1. En Telegram busca **@BotFather** → `/newbot` → ponle nombre → te da un **token**.
2. Abre tu bot nuevo y escríbele cualquier cosa (ej. "hola").
3. Abre en el navegador `https://api.telegram.org/botTU_TOKEN/getUpdates` y copia el número de `"chat":{"id": ...}`.
4. Crea los secrets `TELEGRAM_TOKEN` y `TELEGRAM_CHAT_ID`.

### ntfy (notificación push, sin crear cuenta)
1. Instala la app **ntfy** (Android/iPhone) y suscríbete a un tema con un nombre difícil de adivinar, ej. `precios-ivan-8x7k2q`.
2. Crea el secret `NTFY_TOPIC` con ese nombre.

### WhatsApp (CallMeBot, gratis pero no oficial)
1. Agrega el número de CallMeBot que figura en https://www.callmebot.com/blog/free-api-whatsapp-messages/ y envíale el mensaje de activación que indica la página.
2. Te responde con tu **apikey**. Crea los secrets `CALLMEBOT_PHONE` (con código de país, ej. `51987654321`) y `CALLMEBOT_APIKEY`.

## 4. Probar

**Actions → Revisar precios → Run workflow.** Al terminar, la web muestra los productos.
Para probar solo los avisos en tu PC: `python monitor.py --probar-aviso` (con las variables de entorno puestas).

## Agregar o quitar productos

**Desde la web:** usa el formulario "Agregar producto" (enlace, nombre opcional y precio objetivo)
o los botones "Cambiar objetivo" / "Quitar" de cada tarjeta. Se abre GitHub con una solicitud ya
llena: pulsa **Create** y en 1–2 minutos el workflow "Gestionar productos" actualiza la lista,
revisa el precio de inmediato y cierra la solicitud con un comentario. Solo se aceptan solicitudes
del dueño o miembros del repositorio.

**A mano:** también puedes editar `productos.json` en GitHub (ícono del lápiz).

## Bot de Telegram

Escríbele a tu bot:
- `/productos` → todos tus productos con foto, precio internet, precio con tarjeta, meta y enlace
- `/alcanzados` → solo los que ya llegaron a tu meta
- `/ayuda` → comandos

El workflow "Bot de Telegram" revisa los mensajes cada 5 minutos (GitHub a veces demora unos minutos más).

## Cómo avisa

- Avisa cuando el precio **internet o el precio con tarjeta** queda en o por debajo de tu meta. El aviso llega con la misma ficha que `/productos` (foto, precios, meta y enlace).
- Si al día siguiente sigue igual, **no repite**; si baja más, vuelve a avisar.
- Si sube por encima del objetivo y luego vuelve a bajar, avisa otra vez.
- Si un producto no se puede leer 3 días seguidos (agotado, la web cambió, bloqueo), te avisa una vez.

## Si la tienda bloquea a GitHub

Algunas tiendas bloquean los servidores de GitHub. Si la web muestra "La tienda bloqueó la consulta",
ejecuta `monitor.py` en tu PC con el Programador de tareas de Windows (una vez al día) y sube
`docs/datos.json` con git; la web y los avisos funcionan igual.
