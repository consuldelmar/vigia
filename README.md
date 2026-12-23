# Vigía

Panel de estado de mis proyectos automáticos. Se revisa solo cada hora en GitHub Actions, sin servidor
y sin gastar tokens de Claude.

**Panel:** `https://consuldelmar.github.io/vigia/`

## Qué revisa

| Proyecto | Comprobaciones |
|---|---|
| EU Agri Tracker | última actualización correcta, fallos de Actions en 24 h, problemas en la recogida, que la web y el resumen para El Parte respondan |
| SPX Sim | avisos abiertos del vigía propio, ticks con el mercado abierto, que el último día de mercado esté registrado en los dos modos, aprendizaje nocturno, fallos de Actions, web |
| Ideopolis | que la web y la imagen para compartir respondan; el estado del último despliegue de Vercel si hay `VIGIA_TOKEN` |

Tres niveles: **bien**, **aviso** (solo en el panel) y **fallo**.

## Avisos por correo

Si algo pasa a **fallo**, el vigía abre un único issue «Algo falla» con la etiqueta `vigia` y GitHub te lo
manda por correo. Si cambia lo que falla, añade un comentario. Cuando todo vuelve a funcionar, lo cierra solo.
Los avisos amarillos no mandan correo.

## Ideopolis (repositorio privado)

Para ver el estado del despliegue de Vercel hace falta un token de solo lectura:

1. GitHub → Settings → Developer settings → Fine-grained tokens → **Generate new token**.
2. Repository access: *Only select repositories* → `ideoscope`. Permissions → Repository → **Commit statuses: Read-only**.
3. En este repositorio: Settings → Secrets and variables → Actions → **New repository secret**,
   nombre `VIGIA_TOKEN`, y pega el token.

Sin el token, el panel solo comprueba que la web responde.

## Lo que no ve

El Parte y las tareas programadas de Claude viven en claude.ai y GitHub no puede verlas.

## Mantenimiento

- Festivos de la bolsa de Nueva York: lista `NYSE_HOLIDAYS` en `check.py`; añade los de cada año nuevo.
- Para añadir un proyecto: una función más en `check.py` y su llamada en `main()`.
- Para probarlo a mano: Actions → Vigía → Run workflow.
