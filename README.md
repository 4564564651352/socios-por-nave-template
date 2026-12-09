# Socios / Exportadores por nave · Plantilla

Dashboard web (modo oscuro, HTML + JavaScript, sin backend) para seguir envíos de fruta (p. ej. cerezas) por **nave**, **exportador** e **importador**: filtros, tarjetas de totales, panel de **llegadas**, gráficos interactivos, ficha por exportador y exportación a Excel.

> ⚠️ **Todos los datos de esta plantilla son ficticios.** Exportadores, importadores, naves, contenedores e IMO son inventados ("Exportadora Ejemplo A", "Importador Demo 01", "MV Sample Star", `SMPL0000001`, `9000001`). Reemplázalos por los tuyos.

---

## Español

### Qué hace
- **Filtros**: Vía, Destino, Exportador, Importador, Fruta, Variedad, Semana y Barco. El filtro Importador depende del Exportador elegido.
- **Tarjetas**: contenedores (cajas ÷ 3.500), cajas, exportadores con carga, naves y envíos.
- **Llegadas a China y Hong Kong**: naves agrupadas por fecha de llegada (ya en China, próximos 7 días, 8 a 14 días, más adelante, sin ETA), con la fuente del ETA (VF / ARRIBOS / Fullcargo).
- **Gráficos (Chart.js)**: volumen de cada exportador por barco, y contenedores por variedad (o por barco si eliges un exportador). Son clicables y aplican filtros.
- **Tablas**: resumen por exportador (clic abre la ficha con el detalle de ETA Fullcargo vs VesselFinder y la diferencia en horas), contenedores por cliente/importador con estado de inspección (verde = inspeccionado, rojo = pendiente) y detalle de envíos.
- **Descargar XLS filtrado** (SheetJS/xlsx).

### Estructura
```
.
├── index.html                      # Página del dashboard (UI + lógica)
├── data.json                       # Envíos (datos de ejemplo)
├── arribos_ctrs.json               # Contenedores por importador y estado de inspección (ejemplo)
├── vf_vessels.json                 # Lista nave → IMO para el cruce con VesselFinder (ejemplo)
├── vf_etas_found.json              # Resultado del cruce de ETA con VesselFinder (ejemplo)
├── check_eta.py                    # Cruce ETA original vs VesselFinder (offline si no hay API key)
├── apply_eta_priority.py           # Aplica la prioridad de ETA: VesselFinder > hoja de seguimiento > fuente original
├── sync.py                         # Placeholder para tu sincronización con la hoja de seguimiento
├── vendor/                         # Chart.js y SheetJS servidos localmente (sin CDN)
├── examples/
│   ├── arribos_sheet.example.json  # Formato de la hoja de seguimiento (naves y ETA)
│   └── vf_run.example.json         # Formato de una corrida de VesselFinder
├── screenshots/                    # Capturas con datos de ejemplo
├── .env.example                    # Variables de entorno (sin claves reales)
└── .gitignore
```

### Ejecutar en local
Necesitas un servidor HTTP estático (abrir `index.html` con `file://` no funciona porque la página lee los JSON con `fetch`).

```bash
cd socios-por-nave-template
python3 -m http.server 8000
# abre http://localhost:8000
```

Para probar el cruce de ETA sin API key (modo demo, modifica `data.json`; haz respaldo antes):
```bash
python3 check_eta.py --demo --dry-run
```

### Dónde poner tus datos y parámetros
| Qué | Dónde |
|---|---|
| Envíos | `data.json` (lista de objetos, ver formato abajo) |
| Contenedores e inspección por importador | `arribos_ctrs.json` → clave `ctrs` |
| Lista de exportadores del filtro | `index.html` → `ARRIBOS_EXPORTERS` |
| Alias de exportadores (unir variantes) | `index.html` → `EXPORTER_ALIASES` (y la constante `GRUPO_DEMO`) |
| Etiquetas cortas de exportador | `index.html` → `EXPORTER_LABELS` |
| Lista de importadores del filtro | `index.html` → `ARRIBOS_IMPORTERS` |
| Exportador → sus importadores | `index.html` → `ARRIBOS_EXPORTER_IMPORTERS` |
| Alias de importadores | `index.html` → objeto `aliases` dentro de `importerNorm()` |
| Cajas por contenedor | `index.html` → `BOXES_PER_CONT` (3500) |
| Título de la página | `index.html` → `<title>` y `<h1>` |
| Naves → IMO | `vf_vessels.json` |
| API key de VesselFinder (opcional, de pago) | copia `.env.example` a `.env`, completa `VESSELFINDER_API_KEY=` y `chmod 600 .env` |
| ID de tu Google Sheet | no está en el código; si tu sincronización lo usa, guárdalo en `.env` como `<YOUR_SHEET_ID>` |

Borra el aviso amarillo "PLANTILLA · DATOS DE EJEMPLO" de `index.html` (línea con `sample-banner`) cuando uses datos reales.

**Formato de `data.json`** (un objeto por envío):
```json
{
  "vessel": "MV Sample Star",
  "destino": "Shanghai",
  "eta": "2026-12-11",
  "exporter": "EXPORTADORA EJEMPLO A",
  "importer": "IMPORTADOR DEMO 01",
  "fruit": "Cerezas",
  "variety": "Santina",
  "kilograms": 17500,
  "boxes": 7000,
  "week": 50,
  "via": "Marítimo",
  "eta_fullcargo": "2026-12-11",
  "eta_vesselfinder": "2026-12-11T08:00",
  "eta_vesselfinder_port": "Shanghai, China",
  "last_check": "2026-12-09T09:00:00+08:00",
  "diferencia_horas": 8.0,
  "status": "INSPECCIONADO",
  "inspected": true,
  "in_arribos_sheet": true,
  "eta_arribos": "2026-12-12"
}
```
Solo `vessel`, `destino`, `eta`, `exporter`, `importer`, `fruit`, `variety`, `boxes` y `via` son necesarios para lo básico; los campos de ETA de VesselFinder y de la hoja de seguimiento son opcionales.

**Formato de `arribos_ctrs.json`**: `{"generated": "...", "source": "...", "ctrs": [{"vessel","destino","eta","exporter","importer","fruit","container","status","inspected"}], "by_importer": {...}}`.

### Prioridad del ETA en "Llegadas"
1. **VesselFinder**, si su ETA es usable (puerto en el Sur de China / Shanghai, o el mismo puerto del destino de la nave, y no está en el pasado).
2. Si no, el **ETA de tu hoja de seguimiento** (`eta_arribos`, si `in_arribos_sheet` es verdadero).
3. Si no, el **ETA de la fuente original** (`eta_fullcargo` / `eta`).

Para recalcular:
```bash
python3 apply_eta_priority.py data.json examples/vf_run.example.json examples/arribos_sheet.example.json vf_etas_found.json 2026-12-09T09:00:00+08:00 2026-12-09
```

### Desplegar en cualquier VPS (genérico)
```bash
# 1. Sube la carpeta al servidor
scp -i <TU_LLAVE_SSH> -r socios-por-nave-template <USUARIO>@<IP_DEL_SERVIDOR>:/opt/

# 2. En el servidor: sirve los archivos estáticos
ssh -i <TU_LLAVE_SSH> <USUARIO>@<IP_DEL_SERVIDOR>
cd /opt/socios-por-nave-template
python3 -m http.server <PUERTO> --bind 0.0.0.0
# abre http://<IP_DEL_SERVIDOR>:<PUERTO>
```
Para producción usa **nginx** (o Caddy) apuntando a la carpeta, y opcionalmente un servicio systemd para que arranque solo. Protege el acceso (autenticación básica, firewall o VPN) si tus datos reales no deben ser públicos.

Tareas programadas (cron) opcionales:
```
0 6 * * 1   cd /opt/socios-por-nave-template && python3 check_eta.py --weekly
0 7 * * *   cd /opt/socios-por-nave-template && python3 check_eta.py --near
```

### Capturas (datos de ejemplo)
| Vista general | Un exportador seleccionado |
|---|---|
| ![Vista general](screenshots/01-vista-general.png) | ![Exportador filtrado](screenshots/02-exportador-filtrado.png) |

| Llegadas | Tablas y detalle |
|---|---|
| ![Llegadas](screenshots/03-llegadas.png) | ![Tablas](screenshots/04-tablas-detalle.png) |

---

## English (short)

Static dark-mode dashboard (HTML + JavaScript, no backend) to track fruit shipments by **vessel**, **exporter** and **importer**: filters (importer depends on exporter), totals, arrivals panel with ETA source (VesselFinder > tracking sheet > original source), clickable Chart.js charts, per-exporter detail and Excel export.

**All data in this template is fictitious** (e.g. "Exportadora Ejemplo A", "Importador Demo 01", "MV Sample Star", containers `SMPL0000001`, IMO `9000001`).

- Run locally: `python3 -m http.server 8000` → http://localhost:8000
- Your shipments: `data.json`; container/inspection list: `arribos_ctrs.json`
- Partner lists, aliases and boxes-per-container: constants near the top of the `<script>` in `index.html`
- Vessel → IMO list: `vf_vessels.json`; optional paid VesselFinder key: copy `.env.example` to `.env`
- Deploy on any VPS: copy the folder to `/opt/`, serve it with `python3 -m http.server <PUERTO>` or nginx at `http://<IP_DEL_SERVIDOR>:<PUERTO>`
- Never commit `.env`, real IPs, keys or real partner data.
