"""
Bundle the interface into ONE self-contained HTML file (no server, no Python needed): CSS, data,
offline engine, MapLibre, map, translations and app are inlined and EJ_MODE is set to "static". Double-click to open.
Run:  python tools/build_preview.py   →  dist/explore-ksa-preview.html
"""
import re
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
S = ROOT / "static"
html = (S / "index.html").read_text("utf-8")
title = re.search(r"<title>.*?</title>", html).group(0)
fonts = re.search(r'<link rel="stylesheet" href="https://fonts.googleapis.com[^>]+>', html).group(0)
app = html.split("<!--APP-->")[1].split("<!--/APP-->")[0]
css = (S / "vendor/maplibre/maplibre-gl.css").read_text("utf-8") + "\n" + (S / "styles.css").read_text("utf-8") + "\n" + (S / "design.css").read_text("utf-8")
js = "\n".join((S / f).read_text("utf-8") for f in ("vendor/maplibre/maplibre-gl.js", "data.js", "i18n.js", "scenes.js", "city-photos.js", "engine.js", "map.js", "app.js"))
assert "</script" not in js.lower(), "a script contains </script>"
out = f"""<!doctype html>
<html lang="ar" dir="rtl" data-city="jeddah">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1, viewport-fit=cover">
{title}
{fonts}
<script>try{{var t=localStorage.getItem("ksa-theme");if(t==="light"||t==="dark")document.documentElement.dataset.theme=t;}}catch(e){{}}document.documentElement.dataset.mode=document.documentElement.dataset.theme||(window.matchMedia&&matchMedia("(prefers-color-scheme: dark)").matches?"dark":"light");</script>
<style>
{css}
</style>
</head>
<body>
{app}
<script>window.EJ_MODE = "static";</script>
<script>
{js}
</script>
</body>
</html>
"""
dist = ROOT / "dist"
dist.mkdir(exist_ok=True)
(dist / "explore-ksa-preview.html").write_text(out, "utf-8")
print(f"wrote dist/explore-ksa-preview.html ({len(out.encode()) // 1024} KB)")
