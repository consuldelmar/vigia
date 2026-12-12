"""Vigía: revisa cada hora que los proyectos automáticos de Cónsul funcionan y publica un panel.

- Lee la API pública de GitHub (ejecuciones de Actions, issues de aviso, estado de despliegue)
  y los datos publicados por cada proyecto.
- Escribe _site/index.html (el panel) y estado.json (el resultado).
- Si algo está en FALLO, abre o actualiza un issue «Algo falla» (GitHub lo envía por correo);
  cuando todo vuelve a estar bien, lo cierra. Los AVISOS solo salen en el panel.

Sin dependencias: solo la biblioteca estándar de Python.
"""

from __future__ import annotations

import datetime as dt
import html
import json
import os
import sys
import urllib.error
import urllib.request
from zoneinfo import ZoneInfo

OWNER = "consuldelmar"
TOKEN = os.getenv("GITHUB_TOKEN", "")
PRIVATE_TOKEN = os.getenv("VIGIA_TOKEN", "")          # opcional: para repos privados (ideoscope)
REPO = os.getenv("GITHUB_REPOSITORY", f"{OWNER}/vigia")
NOW = dt.datetime.now(dt.timezone.utc)
MADRID = ZoneInfo("Europe/Madrid")
NY = ZoneInfo("America/New_York")

OK, AVISO, FALLO, INFO = "ok", "aviso", "fallo", "info"
RANK = {OK: 0, INFO: 0, AVISO: 1, FALLO: 2}

# Festivos de la bolsa de Nueva York (NYSE). Hay que añadir los de cada año nuevo.
NYSE_HOLIDAYS = {
    "2026-01-01", "2026-01-19", "2026-02-16", "2026-04-03", "2026-05-25", "2026-06-19", "2026-07-03",
    "2026-09-07", "2026-11-26", "2026-12-25",
    "2027-01-01", "2027-01-18", "2027-02-15", "2027-03-26", "2027-05-31", "2027-06-18", "2027-07-05",
    "2027-09-06", "2027-11-25", "2027-12-24",
}


# ---------------------------------------------------------------- utilidades

def get(url: str, token: str = "", raw: bool = False, timeout: int = 25):
    req = urllib.request.Request(url, headers={"User-Agent": "vigia-consuldelmar"})
    if "api.github.com" in url:
        req.add_header("Accept", "application/vnd.github+json")
        if token:
            req.add_header("Authorization", f"Bearer {token}")
    try:
        with urllib.request.urlopen(req, timeout=timeout) as r:
            body = r.read()
            return r.status, (body.decode("utf-8", "replace") if raw else json.loads(body or b"null"))
    except urllib.error.HTTPError as e:
        return e.code, None
    except Exception as e:  # noqa: BLE001 — red caída, timeout, JSON roto
        return 0, str(e)


def api(path: str, token: str | None = None):
    return get(f"https://api.github.com/{path}", TOKEN if token is None else token)


def ts(s: str | None) -> dt.datetime | None:
    if not s:
        return None
    return dt.datetime.fromisoformat(s.replace("Z", "+00:00"))


def edad(t: dt.datetime | None) -> str:
    if not t:
        return "nunca"
    m = int((NOW - t).total_seconds() // 60)
    if m < 60:
        return f"hace {m} min"
    if m < 48 * 60:
        return f"hace {m // 60} h"
    return f"hace {m // 1440} días"


def horas(t: dt.datetime | None) -> float:
    return 1e9 if not t else (NOW - t).total_seconds() / 3600


def check(nombre: str, estado: str, detalle: str, url: str = "") -> dict:
    return {"nombre": nombre, "estado": estado, "detalle": detalle, "url": url}


def runs(repo: str, workflow: str, n: int = 30, token: str | None = None) -> list:
    code, data = api(f"repos/{OWNER}/{repo}/actions/workflows/{workflow}/runs?per_page={n}", token)
    return (data or {}).get("workflow_runs", []) if code == 200 else []


def web(nombre: str, url: str, grave: str = FALLO) -> dict:
    code, _ = get(url, raw=True)
    if code == 200:
        return check(nombre, OK, "responde", url)
    return check(nombre, grave, f"no responde (código {code or 'sin conexión'})", url)


def last_success(rs: list) -> dict | None:
    return next((r for r in rs if r.get("conclusion") == "success"), None)


def failed_recent(repo: str, hours: int = 24, token: str | None = None) -> dict:
    code, data = api(f"repos/{OWNER}/{repo}/actions/runs?per_page=100&status=failure", token)
    if code != 200:
        return check("Fallos de Actions (24 h)", AVISO, f"no se pudo consultar (código {code})")
    bad = [r for r in data.get("workflow_runs", []) if horas(ts(r.get("created_at"))) <= hours]
    if not bad:
        return check("Fallos de Actions (24 h)", OK, "ninguno")
    names: dict[str, int] = {}
    for r in bad:
        names[r["name"]] = names.get(r["name"], 0) + 1
    txt = ", ".join(f"{k} ×{v}" for k, v in names.items())
    # Un fallo suelto que la siguiente ejecución ya ha cubierto es un aviso, no una avería
    return check("Fallos de Actions (24 h)", AVISO, txt, bad[0].get("html_url", ""))


def open_alert_issues(repo: str, label: str) -> dict | None:
    code, data = api(f"repos/{OWNER}/{repo}/issues?labels={label}&state=open&per_page=5")
    if code == 200 and data:
        i = data[0]
        return check("Aviso abierto en el repositorio", FALLO, i["title"], i["html_url"])
    return None


# ---------------------------------------------------------------- proyectos

def tracker() -> dict:
    repo, site = "eu-agri-tracker", f"https://{OWNER}.github.io/eu-agri-tracker/"
    out = []
    rs = runs(repo, "update.yml")
    ok = last_success(rs)
    h = horas(ts(ok and ok["updated_at"]))
    est = OK if h <= 13 else AVISO if h <= 30 else FALLO
    out.append(check("Última actualización correcta", est, edad(ts(ok and ok["updated_at"])),
                     (ok or {}).get("html_url", "")))
    done = [r for r in rs if r.get("status") == "completed"][:2]
    if len(done) == 2 and all(r.get("conclusion") == "failure" for r in done):
        out.append(check("Últimas ejecuciones", FALLO, "las dos últimas han fallado", done[0]["html_url"]))
    out.append(failed_recent(repo))
    code, st = get(f"https://raw.githubusercontent.com/{OWNER}/{repo}/main/data/status.json")
    if code == 200 and isinstance(st, dict):
        probs = st.get("problems") or []
        errs = st.get("request_errors", 0)
        if probs:
            out.append(check("Recogida de datos", AVISO, f"{len(probs)} problema(s): {str(probs[0])[:120]}"))
        elif errs:
            out.append(check("Recogida de datos", AVISO, f"{errs} petición(es) con error en la última ejecución"))
        else:
            out.append(check("Recogida de datos", OK,
                             f"{st.get('files', '?')} expedientes, {st.get('changes', 0)} cambio(s) en la última"))
    out.append(web("Web", site))
    code, md = get(site + "parte.md", raw=True)
    if code == 200 and isinstance(md, str) and "Generado:" in md:
        gen = md.split("Generado:", 1)[1].split("(", 1)[0].strip()
        h = horas(ts(gen))
        out.append(check("Resumen para El Parte", OK if h <= 30 else AVISO, f"generado {edad(ts(gen))}",
                         site + "parte.md"))
    else:
        out.append(check("Resumen para El Parte", AVISO, "no publicado todavía", site + "parte.md"))
    return {"id": repo, "nombre": "EU Agri Tracker", "url": site,
            "repo": f"https://github.com/{OWNER}/{repo}", "checks": out}


def trading_day(d: dt.date) -> bool:
    return d.weekday() < 5 and d.isoformat() not in NYSE_HOLIDAYS


def spx() -> dict:
    repo, site = "spx-sim", f"https://{OWNER}.github.io/spx-sim/"
    out = []
    alert = open_alert_issues(repo, "vigia")
    if alert:
        out.append(alert)
    ny = NOW.astimezone(NY)
    open_now = trading_day(ny.date()) and dt.time(9, 40) <= ny.time() <= dt.time(16, 0)
    ticks = runs(repo, "tick.yml", 20)
    ok = last_success(ticks)
    if open_now:
        m = horas(ts(ok and ok["updated_at"])) * 60
        est = OK if m <= 20 else AVISO if m <= 45 else FALLO
        out.append(check("Ticks con el mercado abierto", est, f"último correcto {edad(ts(ok and ok['updated_at']))}",
                         (ok or {}).get("html_url", "")))
    else:
        out.append(check("Ticks", INFO, f"mercado cerrado · último tick correcto {edad(ts(ok and ok['updated_at']))}"))
    # Último día de mercado ya cerrado (el cierre se registra tras las 16:00 de NY; margen hasta las 17:30)
    d = ny.date() if ny.time() >= dt.time(17, 30) else ny.date() - dt.timedelta(days=1)
    while not trading_day(d):
        d -= dt.timedelta(days=1)
    want = d.isoformat()
    for fname, label in (("mom_days.json", "Día registrado · momentum"), ("days.json", "Día registrado · conservador")):
        code, data = get(f"https://raw.githubusercontent.com/{OWNER}/{repo}/main/docs/data/{fname}")
        dates = {x.get("date") for x in data} if code == 200 and isinstance(data, list) else set()
        last = max(dates) if dates else "—"
        out.append(check(label, OK if want in dates else FALLO,
                         f"último {last}" + ("" if want in dates else f" · falta el {want}")))
    nightly = runs(repo, "nightly.yml", 5)
    done = next((r for r in nightly if r.get("status") == "completed"), None)
    if done:
        est = OK if done.get("conclusion") == "success" else AVISO
        out.append(check("Aprendizaje nocturno", est, f"{done.get('conclusion')} · {edad(ts(done['updated_at']))}",
                         done["html_url"]))
    out.append(failed_recent(repo))
    out.append(web("Web", site))
    return {"id": repo, "nombre": "SPX Sim", "url": site, "repo": f"https://github.com/{OWNER}/{repo}",
            "checks": out}


def ideoscope() -> dict:
    repo, site = "ideoscope", "https://myideoscope.vercel.app/"
    out = [web("Web", site), web("Imagen para compartir", site + "api/og", AVISO)]
    if PRIVATE_TOKEN:
        code, data = api(f"repos/{OWNER}/{repo}/commits/main/status", PRIVATE_TOKEN)
        if code == 200:
            state = data.get("state")
            est = {"success": OK, "pending": INFO}.get(state, FALLO)
            vercel = next((s for s in data.get("statuses", []) if "vercel" in s.get("context", "").lower()), {})
            out.append(check("Último despliegue en Vercel", est, state or "?", vercel.get("target_url", "")))
        else:
            out.append(check("Último despliegue en Vercel", AVISO, f"no se pudo consultar (código {code})"))
    else:
        out.append(check("Último despliegue en Vercel", INFO,
                         "repositorio privado: falta el secreto VIGIA_TOKEN para verlo (ver README)"))
    return {"id": repo, "nombre": "Ideoscope", "url": site, "repo": f"https://github.com/{OWNER}/{repo}",
            "checks": out}


def fuera_de_alcance() -> dict:
    return {"id": "claude", "nombre": "El Parte y tareas programadas de Claude", "url": "", "repo": "",
            "checks": [check("Vigilancia", INFO,
                             "Viven en claude.ai y GitHub no puede verlas. Si fallan, pregúntale a Claude "
                             "«¿cómo van mis tareas programadas?» y lo revisa.")]}


# ---------------------------------------------------------------- salida

def overall(p: dict) -> str:
    return max((c["estado"] for c in p["checks"]), key=lambda s: RANK[s], default=OK)


def render(projects: list, generated: str) -> str:
    color = {OK: "ok", INFO: "info", AVISO: "warn", FALLO: "bad"}
    word = {OK: "Bien", INFO: "Info", AVISO: "Aviso", FALLO: "Fallo"}
    worst = max((overall(p) for p in projects), key=lambda s: RANK[s])
    head = {OK: "Todo funciona", INFO: "Todo funciona", AVISO: "Funciona, con algún aviso",
            FALLO: "Algo falla"}[worst]
    cards = []
    for p in projects:
        st = overall(p)
        rows = "".join(
            f'<li class="{color[c["estado"]]}"><span class="dot"></span><span class="n">{html.escape(c["nombre"])}</span>'
            f'<span class="d">{html.escape(c["detalle"])}'
            + (f' · <a href="{html.escape(c["url"])}">ver</a>' if c["url"] else "") + "</span></li>"
            for c in p["checks"])
        links = " · ".join(x for x in (
            f'<a href="{p["url"]}">web</a>' if p["url"] else "",
            f'<a href="{p["repo"]}">repositorio</a>' if p["repo"] else "") if x)
        cards.append(f'<section class="card"><header><h2>{html.escape(p["nombre"])}</h2>'
                     f'<span class="pill {color[st]}">{word[st]}</span></header>'
                     f'<ul>{rows}</ul><footer>{links}</footer></section>')
    local = NOW.astimezone(MADRID).strftime("%d/%m/%Y %H:%M")
    return f"""<!DOCTYPE html>
<html lang="es"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1">
<title>Vigía · {head}</title>
<style>
:root{{--bg:#f7f8f6;--card:#fff;--ink:#1d2421;--mute:#66706b;--line:#e3e7e4;--ok:#2f8f5b;--warn:#c98a12;--bad:#c23b3b;--info:#8a7fb8}}
@media (prefers-color-scheme:dark){{:root{{--bg:#151917;--card:#1e2421;--ink:#e8ece9;--mute:#9aa39e;--line:#2c3430}}}}
*{{box-sizing:border-box}}body{{margin:0;font:15px/1.45 system-ui,-apple-system,Segoe UI,sans-serif;background:var(--bg);color:var(--ink)}}
main{{max-width:760px;margin:0 auto;padding:22px 16px 40px}}
.top{{display:flex;align-items:center;gap:12px;margin-bottom:4px}}
.big{{width:14px;height:14px;border-radius:50%;background:var(--{color[worst]})}}
h1{{font-size:22px;margin:0}}p.sub{{color:var(--mute);margin:2px 0 18px}}
.card{{background:var(--card);border:1px solid var(--line);border-radius:12px;padding:14px 16px;margin-bottom:14px}}
.card header{{display:flex;justify-content:space-between;align-items:center}}h2{{font-size:17px;margin:0}}
.pill{{font-size:12px;font-weight:600;padding:2px 10px;border-radius:99px;color:#fff;background:var(--ok)}}
.pill.warn{{background:var(--warn)}}.pill.bad{{background:var(--bad)}}.pill.info{{background:var(--info)}}
ul{{list-style:none;margin:10px 0 6px;padding:0}}li{{display:grid;grid-template-columns:14px minmax(120px,38%) 1fr;gap:8px;padding:6px 0;border-top:1px solid var(--line)}}
.dot{{width:9px;height:9px;border-radius:50%;margin-top:6px;background:var(--ok)}}
li.warn .dot{{background:var(--warn)}}li.bad .dot{{background:var(--bad)}}li.info .dot{{background:var(--info)}}
.n{{font-weight:550}}.d{{color:var(--mute)}}li.bad .d{{color:var(--bad)}}
a{{color:var(--info)}}footer{{font-size:13px;color:var(--mute)}}
@media (max-width:520px){{li{{grid-template-columns:14px 1fr}}.d{{grid-column:2}}}}
</style></head><body><main>
<div class="top"><span class="big"></span><h1>{head}</h1></div>
<p class="sub">Revisado el {local} (hora de Madrid) · se revisa cada hora · <a href="https://github.com/{REPO}/issues">avisos</a></p>
{''.join(cards)}
</main></body></html>"""


def notify(projects: list, generated: str) -> None:
    """Un único issue «Algo falla»: se abre con el primer fallo, se comenta si cambia y se cierra al arreglarse."""
    if not TOKEN or "/" not in REPO:
        return
    fails = [f"- **{p['nombre']}** · {c['nombre']}: {c['detalle']}" + (f" ([ver]({c['url']}))" if c["url"] else "")
             for p in projects for c in p["checks"] if c["estado"] == FALLO]
    code, issues = api(f"repos/{REPO}/issues?labels=vigia&state=open&per_page=5")
    current = issues[0] if code == 200 and issues else None

    def post(path: str, payload: dict, method: str = "POST") -> None:
        req = urllib.request.Request(f"https://api.github.com/{path}", data=json.dumps(payload).encode(),
                                     method=method, headers={"Authorization": f"Bearer {TOKEN}",
                                                             "Accept": "application/vnd.github+json",
                                                             "User-Agent": "vigia-consuldelmar"})
        try:
            urllib.request.urlopen(req, timeout=25).read()
        except Exception as e:  # noqa: BLE001
            print(f"aviso no enviado: {e}")

    body = "\n".join(fails)
    if fails and not current:
        post(f"repos/{REPO}/labels", {"name": "vigia", "color": "B60205", "description": "Avisos del vigía"})
        post(f"repos/{REPO}/issues", {"title": f"Algo falla ({len(fails)})", "labels": ["vigia"],
                                      "body": "El vigía ha detectado esto:\n\n" + body +
                                      "\n\nSe cerrará solo cuando todo vuelva a funcionar."})
    elif fails and current:
        prev = current.get("body") or ""
        code, comments = api(f"repos/{REPO}/issues/{current['number']}/comments?per_page=100")
        if comments:
            prev = comments[-1].get("body") or prev
        if body not in prev:
            post(f"repos/{REPO}/issues/{current['number']}/comments", {"body": "Ha cambiado:\n\n" + body})
    elif not fails and current:
        post(f"repos/{REPO}/issues/{current['number']}/comments", {"body": "Todo vuelve a funcionar. ✅"})
        post(f"repos/{REPO}/issues/{current['number']}", {"state": "closed"}, method="PATCH")


def main() -> int:
    projects = []
    for fn in (tracker, spx, ideoscope):
        try:
            projects.append(fn())
        except Exception as e:  # noqa: BLE001 — un proyecto roto no tumba el panel
            projects.append({"id": fn.__name__, "nombre": fn.__name__, "url": "", "repo": "",
                             "checks": [check("Revisión", AVISO, f"el vigía no pudo revisarlo: {e}")]})
    projects.append(fuera_de_alcance())
    generated = NOW.isoformat(timespec="seconds")
    os.makedirs("_site", exist_ok=True)
    with open("_site/index.html", "w", encoding="utf-8") as fh:
        fh.write(render(projects, generated))
    summary = {"generado": generated,
               "estado": {p["id"]: overall(p) for p in projects},
               "fallos": [f"{p['nombre']}: {c['nombre']}" for p in projects for c in p["checks"] if c["estado"] == FALLO]}
    with open("_site/estado.json", "w", encoding="utf-8") as fh:
        json.dump({"resumen": summary, "proyectos": projects}, fh, ensure_ascii=False, indent=1)
    if "--no-notify" not in sys.argv:
        notify(projects, generated)
    print(json.dumps(summary, ensure_ascii=False, indent=1))
    return 0


if __name__ == "__main__":
    sys.exit(main())
