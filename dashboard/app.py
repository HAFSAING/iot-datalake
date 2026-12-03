"""
Tableau de bord du Data Lake IoT.

Lancement : streamlit run dashboard/app.py
Sources   : MinIO, bucket iot-datalake (curated/, quality/, monitoring/)
"""
import json
from datetime import datetime, timezone

import pandas as pd
import plotly.express as px
import plotly.graph_objects as go
import s3fs
import streamlit as st

# --------------------------------------------------------------------------
# Configuration
# --------------------------------------------------------------------------
BUCKET = "iot-datalake"
STORAGE = {"key": "admin", "secret": "admin12345",
           "client_kwargs": {"endpoint_url": "http://localhost:9000"}}

SITE_COLORS = {                      # une couleur fixe par site
    "salle-a": "#257de0",
    "salle-b": "#f47230",
    "entrepot": "#00b894",
    "laboratoire": "#f2a600",
    "serveurs": "#ee7fac",
}
SITE_LABELS = {"salle-a": "Salle A", "salle-b": "Salle B", "entrepot": "Entrepôt",
               "laboratoire": "Laboratoire", "serveurs": "Salle serveurs"}
BLUE, ORANGE, GREY = "#257de0", "#f47230", "#8a9099"
SEQ_SCALE = ["#eef5fe", "#b6d5f8", "#6aabf1", "#257de0", "#1757ac", "#0e3d7e"]
CO2_LIMIT = 1000                     # ppm, seuil usuel de qualité de l'air intérieur

st.set_page_config(page_title="IoT Data Lake", layout="wide",
                   initial_sidebar_state="expanded")

st.markdown("""
<style>
  .block-container {padding-top: 3.5rem; padding-bottom: 2rem; max-width: 1400px;}
  h1, h2, h3 {font-weight: 600; letter-spacing: -0.01em;}
  .page-title {font-size: 1.75rem; font-weight: 600; margin: 0; line-height: 1.3;}
  .page-sub {color: #6b7280; font-size: 0.9rem; margin: 0.15rem 0 1.4rem 0;}
  .kpi {border: 1px solid #e5e7eb; border-radius: 10px; padding: 14px 16px; background: #fff;}
  .kpi-label {color: #6b7280; font-size: 0.8rem; margin-bottom: 4px;}
  .kpi-value {font-size: 1.6rem; font-weight: 600; color: #1f2328; line-height: 1.2;}
  .kpi-sub {color: #6b7280; font-size: 0.78rem; margin-top: 4px; min-height: 1em;}
  .section {font-size: 1rem; font-weight: 600; margin: 1.6rem 0 0 0;}
  .section-sub {color: #6b7280; font-size: 0.82rem; margin: 0.1rem 0 0.4rem 0;}
  .badge {display: inline-block; padding: 2px 10px; border-radius: 999px;
          font-size: 0.78rem; font-weight: 600;}
  .badge-ok {background: #e6f4ea; color: #1e6b34;}
  .badge-ko {background: #fdecea; color: #a1281c;}
  .sidebar-brand {font-size: 1.05rem; font-weight: 600; margin-bottom: 0;}
  .sidebar-sub {color: #6b7280; font-size: 0.8rem; margin-bottom: 1rem;}
  [data-testid="stSidebar"] {border-right: 1px solid #e5e7eb;}
  footer {visibility: hidden;}
</style>
""", unsafe_allow_html=True)


# --------------------------------------------------------------------------
# Accès aux données (cache de 60 s)
# --------------------------------------------------------------------------
@st.cache_resource
def get_fs():
    return s3fs.S3FileSystem(**STORAGE)


@st.cache_data(ttl=60)
def load_curated():
    hourly = pd.read_parquet(f"s3://{BUCKET}/curated/hourly_by_device.parquet",
                             storage_options=STORAGE)
    daily = pd.read_parquet(f"s3://{BUCKET}/curated/daily_by_site.parquet",
                            storage_options=STORAGE)
    hourly["hour"] = pd.to_datetime(hourly["hour"], utc=True)
    return hourly, daily


@st.cache_data(ttl=60)
def load_jsonl(prefix):
    fs = get_fs()
    rows = []
    for path in sorted(fs.glob(f"{BUCKET}/{prefix}/**/*.jsonl")):
        with fs.open(path, "r") as f:
            rows += [json.loads(line) for line in f if line.strip()]
    return pd.DataFrame(rows)


@st.cache_data(ttl=60)
def load_json_files(prefix):
    fs = get_fs()
    docs = []
    for path in sorted(fs.glob(f"{BUCKET}/{prefix}/**/*.json")):
        with fs.open(path, "r") as f:
            docs.append(json.load(f))
    return docs


@st.cache_data(ttl=60)
def storage_mb():
    fs = get_fs()
    zones = {"raw": "raw/iot", "processed": "processed/iot", "curated": "curated"}
    return {name: fs.du(f"{BUCKET}/{prefix}") / 1e6 for name, prefix in zones.items()}


# --------------------------------------------------------------------------
# Composants d'affichage
# --------------------------------------------------------------------------
def fmt_int(n):
    return f"{int(n):,}".replace(",", " ")


def kpi(col, label, value, sub=""):
    col.markdown(f'<div class="kpi"><div class="kpi-label">{label}</div>'
                 f'<div class="kpi-value">{value}</div>'
                 f'<div class="kpi-sub">{sub}</div></div>', unsafe_allow_html=True)


def section(title, subtitle=""):
    st.markdown(f'<div class="section">{title}</div>'
                f'<div class="section-sub">{subtitle}</div>', unsafe_allow_html=True)


def badge(status):
    ok = status == "PASSED"
    label = "Conforme" if ok else "Non conforme"
    return f'<span class="badge {"badge-ok" if ok else "badge-ko"}">{label}</span>'


def show(fig, height=340, hover="x unified"):
    fig.update_layout(
        height=height, margin=dict(l=0, r=10, t=10, b=0),
        font=dict(family="Source Sans Pro, Arial, sans-serif", size=12, color="#1f2328"),
        plot_bgcolor="rgba(0,0,0,0)", paper_bgcolor="rgba(0,0,0,0)",
        legend=dict(orientation="h", yanchor="bottom", y=1.02, x=0, title=None),
        hovermode=hover, hoverlabel=dict(bgcolor="white"),
    )
    fig.update_xaxes(showgrid=False, linecolor="#d0d4da", title=None)
    fig.update_yaxes(gridcolor="#eef0f3", zeroline=False)
    st.plotly_chart(fig, width="stretch", config={"displaylogo": False,
                                                   "modeBarButtonsToRemove": ["lasso2d", "select2d"]})


def fr_dates(fig):
    """Dates au format français sur l'axe horizontal."""
    fig.update_xaxes(tickformat="%d/%m\n%Hh", hoverformat="%d/%m/%Y %H:%M")
    return fig


def site_lines(data, y, ytitle):
    fig = px.line(data, x="hour", y=y, color="site_label",
                  color_discrete_map={SITE_LABELS[k]: v for k, v in SITE_COLORS.items()},
                  labels={y: ytitle, "site_label": "Site"})
    fig.update_traces(line=dict(width=2))
    return fr_dates(fig)


# --------------------------------------------------------------------------
# Chargement
# --------------------------------------------------------------------------
try:
    hourly, daily = load_curated()
except Exception as exc:
    st.error(f"Lecture de la zone curated impossible : {exc}")
    st.info("Vérifier que MinIO est démarré et que le notebook 01 a été exécuté.")
    st.stop()

# --------------------------------------------------------------------------
# Barre latérale : navigation et filtres
# --------------------------------------------------------------------------
with st.sidebar:
    st.markdown('<p class="sidebar-brand">IoT Data Lake</p>'
                '<p class="sidebar-sub">Supervision des capteurs et du pipeline</p>',
                unsafe_allow_html=True)
    page = st.radio("Navigation", ["Vue d'ensemble", "Capteurs", "Qualité des données", "Pipeline"],
                    label_visibility="collapsed")
    st.divider()
    sites = st.multiselect("Sites", list(SITE_COLORS), default=list(SITE_COLORS),
                           format_func=lambda s: SITE_LABELS[s])
    dmin, dmax = hourly["hour"].min().date(), hourly["hour"].max().date()
    period = st.date_input("Période", (dmin, dmax), min_value=dmin, max_value=dmax,
                           format="DD/MM/YYYY")
    if st.button("Actualiser les données", width="stretch"):
        st.cache_data.clear()
        st.rerun()
    st.caption(f"Mis à jour le {datetime.now(timezone.utc):%d/%m/%Y à %H:%M} UTC")

start, end = period if isinstance(period, tuple) and len(period) == 2 else (dmin, dmax)
h = hourly[hourly["site"].isin(sites)
           & (hourly["hour"].dt.date >= start) & (hourly["hour"].dt.date <= end)].copy()
h["site_label"] = h["site"].map(SITE_LABELS)
h["expected"] = h.groupby("hour")["n_readings"].transform("max")
h["availability"] = h["n_readings"] / h["expected"]


def header(title, subtitle):
    st.markdown(f'<div class="page-title">{title}</div><div class="page-sub">{subtitle}</div>',
                unsafe_allow_html=True)


if h.empty and page in ("Vue d'ensemble", "Capteurs"):
    header(page, "")
    st.warning("Aucune donnée pour la sélection courante.")
    st.stop()

period_txt = f"du {start:%d/%m/%Y} au {end:%d/%m/%Y}"

# ==========================================================================
# Vue d'ensemble
# ==========================================================================
if page == "Vue d'ensemble":
    header("Vue d'ensemble", f"{len(sites)} site(s) sélectionné(s), {period_txt}")
    reports = load_json_files("quality")
    last_q = max(reports, key=lambda r: r["run_id"]) if reports else None

    c = st.columns(4)
    kpi(c[0], "Mesures analysées", fmt_int(h["n_readings"].sum()),
        f"{h['hour'].nunique()} heures couvertes")
    kpi(c[1], "Capteurs actifs", h["device_id"].nunique(),
        f"répartis sur {h['site'].nunique()} sites")
    kpi(c[2], "Disponibilité moyenne", f"{h['availability'].mean() * 100:.1f} %",
        "mesures reçues / attendues")
    kpi(c[3], "Contrôle qualité", badge(last_q["status"]) if last_q else "n.d.",
        f"dernier contrôle : {last_q['run_id'][:8]}" if last_q else "")

    by_site = (h.groupby(["site_label", "hour"], as_index=False)
                .agg(temp=("temp_mean", "mean"), co2=("co2_mean", "mean")))

    section("Température moyenne horaire", "°C, moyenne des capteurs de chaque site")
    show(site_lines(by_site, "temp", "°C"), 360)

    section("Concentration en CO₂", f"ppm, moyenne horaire ; ligne pointillée : seuil de {CO2_LIMIT} ppm")
    fig = site_lines(by_site, "co2", "ppm")
    fig.add_hline(y=CO2_LIMIT, line_dash="dot", line_color=GREY, line_width=1)
    show(fig, 360)

    section("Synthèse journalière par site")
    d = daily[daily["site"].isin(sites)].copy()
    d["site"] = d["site"].map(SITE_LABELS)
    d["date"] = pd.to_datetime(d["date"]).dt.strftime("%d/%m/%Y")
    st.dataframe(
        d.rename(columns={"site": "Site", "date": "Date", "temp_mean": "Temp. moy. (°C)",
                          "hum_mean": "Humidité moy. (%)", "co2_mean": "CO₂ moy. (ppm)",
                          "co2_max": "CO₂ max (ppm)", "n_devices": "Capteurs",
                          "n_readings": "Mesures"}),
        hide_index=True, width="stretch")

# ==========================================================================
# Capteurs
# ==========================================================================
elif page == "Capteurs":
    header("Capteurs", f"État et disponibilité des capteurs, {period_txt}")

    last_batt = (h.sort_values("hour").groupby(["device_id", "site_label"], as_index=False)
                  ["battery_last"].last())
    dev_avail = h.groupby("device_id")["availability"].mean()

    c = st.columns(4)
    kpi(c[0], "Capteurs suivis", h["device_id"].nunique())
    kpi(c[1], "Disponibilité minimale", f"{dev_avail.min() * 100:.1f} %",
        f"capteur {dev_avail.idxmin()}")
    kpi(c[2], "Heures incomplètes", fmt_int((h["availability"] < 1).sum()),
        "capteur × heure avec mesures manquantes")
    kpi(c[3], "Batterie la plus faible", f"{last_batt['battery_last'].min():.0f} %",
        f"capteur {last_batt.loc[last_batt['battery_last'].idxmin(), 'device_id']}")

    section("Carte de disponibilité",
            "Part des mesures manquantes par capteur et par heure ; les zones foncées signalent une panne")
    pivot = (h.assign(missing=(1 - h["availability"]) * 100)
              .pivot_table(index="device_id", columns="hour", values="missing").fillna(100))
    fig = go.Figure(go.Heatmap(z=pivot.values, x=pivot.columns, y=pivot.index,
                               colorscale=SEQ_SCALE, zmin=0, zmax=100, xgap=1, ygap=1,
                               colorbar=dict(title="% manquant", thickness=12),
                               hovertemplate="%{y}<br>%{x|%d/%m %H:%M}<br>%{z:.0f} % manquant<extra></extra>"))
    fig.update_yaxes(autorange="reversed")
    show(fr_dates(fig), 560, hover="closest")

    left, right = st.columns(2)
    with left:
        section("Niveau de batterie", "Dernière valeur connue, en %")
        b = last_batt.sort_values("battery_last")
        fig = px.bar(b, x="battery_last", y="device_id", color="site_label", orientation="h",
                     color_discrete_map={SITE_LABELS[k]: v for k, v in SITE_COLORS.items()},
                     labels={"battery_last": "%", "device_id": "", "site_label": "Site"})
        fig.update_traces(marker_line_width=0)
        fig.update_xaxes(range=[0, 100])
        show(fig, 520, hover="closest")
    with right:
        section("Détail d'un capteur", "Température et CO₂ horaires")
        device = st.selectbox("Capteur", sorted(h["device_id"].unique()),
                              label_visibility="collapsed")
        dd = h[h["device_id"] == device].sort_values("hour")
        fig = go.Figure()
        fig.add_trace(go.Scatter(x=dd["hour"], y=dd["temp_max"], line=dict(width=0),
                                 showlegend=False, hoverinfo="skip"))
        fig.add_trace(go.Scatter(x=dd["hour"], y=dd["temp_min"], line=dict(width=0),
                                 fill="tonexty", fillcolor="rgba(37,125,224,0.15)",
                                 name="Min / max", hoverinfo="skip"))
        fig.add_trace(go.Scatter(x=dd["hour"], y=dd["temp_mean"], line=dict(color=BLUE, width=2),
                                 name="Température moyenne (°C)"))
        show(fr_dates(fig), 240)
        fig = px.line(dd, x="hour", y="co2_mean", labels={"co2_mean": "ppm"},
                      color_discrete_sequence=[ORANGE])
        fig.add_hline(y=CO2_LIMIT, line_dash="dot", line_color=GREY, line_width=1)
        show(fr_dates(fig), 220)

# ==========================================================================
# Qualité des données
# ==========================================================================
elif page == "Qualité des données":
    header("Qualité des données", "Résultats des contrôles appliqués avant publication dans la zone processed")
    reports = load_json_files("quality")
    if not reports:
        st.info("Aucun rapport de qualité disponible. Exécuter le notebook 01.")
        st.stop()

    last = max(reports, key=lambda r: r["run_id"])
    cols = pd.DataFrame(last["columns"]).T
    th = last["thresholds"]

    c = st.columns(4)
    kpi(c[0], "Statut du dernier contrôle", badge(last["status"]), f"exécution {last['run_id']}")
    kpi(c[1], "Lignes contrôlées", fmt_int(last["rows"]), f"{last['devices']} capteurs")
    kpi(c[2], "Valeurs manquantes", f"{cols['missing_pct'].mean():.2f} %",
        f"moyenne des mesures, seuil {th['max_missing_pct']} %")
    kpi(c[3], "Valeurs aberrantes", f"{cols['outlier_pct'].mean():.2f} %",
        f"moyenne des mesures, seuil {th['max_outlier_pct']} %")

    if last.get("failures"):
        st.error("Règles non respectées : " + " ; ".join(last["failures"]))

    section("Anomalies par mesure", "En % des lignes brutes ; lignes pointillées : seuils d'acceptation")
    long = (cols.reset_index(names="mesure")
                .melt(id_vars="mesure", value_vars=["missing_pct", "outlier_pct"],
                      var_name="type", value_name="pct"))
    long["type"] = long["type"].map({"missing_pct": "Manquantes", "outlier_pct": "Aberrantes"})
    long["mesure"] = long["mesure"].map({"temperature": "Température", "humidity": "Humidité",
                                         "co2": "CO₂", "pressure": "Pression"})
    fig = px.bar(long, x="mesure", y="pct", color="type", barmode="group", text="pct",
                 color_discrete_sequence=[BLUE, ORANGE], labels={"pct": "%", "type": ""})
    fig.update_traces(texttemplate="%{text:.1f} %", textposition="outside",
                      marker_line_width=0, cliponaxis=False)
    for value in {th["max_missing_pct"], th["max_outlier_pct"]}:
        fig.add_hline(y=value, line_dash="dot", line_color=GREY, line_width=1,
                      annotation_text=f"seuil {value} %", annotation_position="top left",
                      annotation_font_color=GREY)
    show(fig, 380, hover="closest")

    section("Historique des contrôles")
    hist = pd.DataFrame([{"Exécution": r["run_id"], "Statut": "Conforme" if r["status"] == "PASSED"
                          else "Non conforme", "Lignes": r["rows"], "Doublons (%)": r["duplicate_pct"]}
                         for r in reports]).sort_values("Exécution", ascending=False)
    st.dataframe(hist, hide_index=True, width="stretch")

# ==========================================================================
# Pipeline
# ==========================================================================
elif page == "Pipeline":
    header("Pipeline", "Supervision de l'ingestion MQTT et des traitements")
    metrics = load_jsonl("monitoring/ingestion")
    runs = load_json_files("monitoring/processing")
    sizes = storage_mb()

    c = st.columns(5)
    if not metrics.empty:
        last = metrics.iloc[-1]
        gap = int(last["received_total"] - last["written_total"] - last["buffer_after"])
        p95 = metrics["latency_p95_ms"].dropna()
        kpi(c[0], "Messages ingérés", fmt_int(last["received_total"]))
        kpi(c[1], "Messages rejetés", fmt_int(last["errors_total"]), "envoyés en dead letter")
        kpi(c[2], "Latence p95", f"{p95.iloc[-1]:.0f} ms" if not p95.empty else "n.d.",
            "mesure → stockage")
        kpi(c[3], "Messages perdus", fmt_int(gap), "reçus − écrits − en attente")
    if sizes["processed"] > 0:
        kpi(c[4], "Compression Parquet", f"÷{sizes['raw'] / sizes['processed']:.1f}",
            f"{sizes['raw']:.1f} Mo → {sizes['processed']:.1f} Mo")

    if metrics.empty:
        st.info("Aucune métrique d'ingestion. Lancer mqtt_to_minio.py et le simulateur.")
    else:
        metrics["ts"] = pd.to_datetime(metrics["ts"], utc=True)
        left, right = st.columns(2)
        with left:
            section("Débit d'ingestion", "Messages par seconde, entre deux écritures")
            fig = px.line(metrics, x="ts", y="throughput_msg_s", markers=True,
                          labels={"throughput_msg_s": "msg/s"}, color_discrete_sequence=[BLUE])
            fig.update_xaxes(tickformat="%H:%M", hoverformat="%d/%m/%Y %H:%M:%S")
            show(fig, 300)
        with right:
            section("Durée d'écriture d'un lot", "Millisecondes, écriture dans MinIO")
            fig = px.line(metrics, x="ts", y="flush_ms", markers=True,
                          labels={"flush_ms": "ms"}, color_discrete_sequence=[BLUE])
            fig.update_xaxes(tickformat="%H:%M", hoverformat="%d/%m/%Y %H:%M:%S")
            show(fig, 300)

    left, right = st.columns([2, 1])
    with left:
        section("Exécutions du traitement")
        if runs:
            r = pd.DataFrame(runs).sort_values("run_id", ascending=False)
            r["status"] = r["status"].map({"PASSED": "Conforme", "FAILED": "Non conforme"})
            st.dataframe(r.rename(columns={
                "run_id": "Exécution", "status": "Statut", "rows_in": "Lignes entrée",
                "rows_out": "Lignes sortie", "rows_removed_duplicates": "Doublons",
                "read_raw_s": "Lecture (s)", "clean_s": "Nettoyage (s)",
                "write_processed_s": "Écriture (s)", "curated_s": "Agrégats (s)",
                "total_s": "Total (s)"}), hide_index=True, width="stretch")
        else:
            st.caption("Aucune exécution enregistrée.")
    with right:
        section("Volume par zone", "Mégaoctets")
        vol = pd.DataFrame({"Zone": ["raw (JSON)", "processed (Parquet)", "curated"],
                            "Mo": [sizes["raw"], sizes["processed"], sizes["curated"]]})
        fig = px.bar(vol, x="Mo", y="Zone", orientation="h", text="Mo",
                     color_discrete_sequence=[BLUE])
        fig.update_traces(texttemplate="%{text:.1f} Mo", textposition="outside",
                          marker_line_width=0, cliponaxis=False)
        fig.update_xaxes(range=[0, vol["Mo"].max() * 1.35], showticklabels=False)
        fig.update_yaxes(autorange="reversed", title=None)
        show(fig, 220, hover="closest")