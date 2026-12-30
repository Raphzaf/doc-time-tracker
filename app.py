"""Doc Time Tracker : où part le temps de l'équipe, et combien ça coûte, sans feuille de temps.

Lancer : streamlit run app.py
"""
import time
from datetime import date, timedelta

import altair as alt
import pandas as pd
import streamlit as st

from doctime import assistant, report, snapshot, ui
from doctime.analytics import (
    NON_BILLABLE,
    accuracy,
    agency_pnl,
    break_even,
    calibration_grid,
    client_pnl,
    compute_sessions,
    enrich,
    forecast,
    insights,
    scenario,
    truth_frame,
    utilization,
)
from doctime.config import DEFAULT_GAP_MIN, DEFAULT_PERIOD_START, DEFAULT_TAIL_MIN, SHARED_DRIVE_NAME

st.set_page_config(page_title="Doc Time Tracker", page_icon="⏱️", layout="wide", initial_sidebar_state="expanded")
st.markdown(ui.CSS, unsafe_allow_html=True)

CONF_LABEL = {"low": "faible", "medium": "moyenne", "high": "haute"}
RANK = {"low": 0, "medium": 1, "high": 2}
KIND = {"application/vnd.google-apps.document": "Google Docs", "application/vnd.google-apps.spreadsheet": "Google Sheets",
        "application/vnd.google-apps.presentation": "Google Slides",
        "application/vnd.openxmlformats-officedocument.presentationml.presentation": "PowerPoint",
        "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet": "Excel",
        "application/vnd.openxmlformats-officedocument.wordprocessingml.document": "Word"}
ATTRIBUTION = {"dossier": "Dossier", "partage": "Partage client", "titre": "Titre"}


def html(markup: str) -> None:
    st.markdown(markup, unsafe_allow_html=True)


def chart(c: alt.Chart) -> None:
    st.altair_chart(c, width="stretch", theme=None)


def local_naive(col: pd.Series, tz: str) -> pd.Series:
    """Heure locale sans fuseau : le navigateur l'affiche telle quelle, quel que soit son propre fuseau."""
    return col.dt.tz_convert(tz).dt.tz_localize(None)


# ---------------------------------------------------------------- données
RECENT_DAYS = 3  # à chaque synchronisation, on ne relit que l'activité réelle récente : rapide même sur un réseau lent


def read_database(recent_only: bool = False) -> tuple[dict, dict]:
    """Toute la base, ou (recent_only) les petites tables + les événements réels des derniers jours."""
    from doctime import repository
    from doctime.db import connect
    t0 = time.perf_counter()
    with connect(autocommit=True) as conn:
        t1 = time.perf_counter()
        frames = repository.load_tables(conn)
        t2 = time.perf_counter()
        frames["events"] = repository.load_events(conn, RECENT_DAYS if recent_only else None)
    timing = {"connexion": t1 - t0, "tables": t2 - t1, "événements": time.perf_counter() - t2}
    return frames, timing


@st.cache_resource
def store() -> dict:
    """Données partagées par toutes les sessions du navigateur. version change à chaque rechargement."""
    return {"frames": None, "origin": None, "at": None, "error": None, "timing": {}, "version": 0}


def full_reload() -> None:
    st_ = store()
    try:
        if snapshot.forced_offline():
            raise ConnectionError("mode hors ligne forcé")
        frames, timing = read_database()
        snapshot.save(frames)
        st_.update(frames=frames, origin="live", at=pd.Timestamp.now(tz="UTC"), error=None, timing=timing)
    except (Exception, SystemExit) as exc:  # base injoignable : on garde (ou on prend) le dernier instantané
        if st_["frames"] is None:
            if not snapshot.exists():
                raise
            frames, saved = snapshot.load()
            st_.update(frames=frames, origin="snapshot", at=pd.Timestamp(saved))
        st_["error"] = str(exc)
    st_["version"] += 1


def recent_reload() -> None:
    """Après une synchronisation : remplace les événements réels récents, recharge les petites tables."""
    st_ = store()
    frames, timing = read_database(recent_only=True)
    # marge d'une heure sous la fenêtre relue : rien n'est perdu ni compté deux fois à la limite
    cutoff = pd.Timestamp.now(tz="UTC") - pd.Timedelta(days=RECENT_DAYS) + pd.Timedelta(hours=1)
    frames["events"] = snapshot.merge_recent(st_["frames"]["events"], frames["events"], cutoff)
    snapshot.save(frames)
    st_.update(frames=frames, origin="live", at=pd.Timestamp.now(tz="UTC"), error=None, timing=timing)
    st_["version"] += 1


def ensure_loaded() -> None:
    """Démarrage instantané : on part de l'instantané local s'il existe, sinon on lit la base."""
    st_ = store()
    if st_["frames"] is not None:
        return
    if snapshot.exists():
        frames, saved = snapshot.load()
        st_.update(frames=frames, origin="snapshot", at=pd.Timestamp(saved), version=st_["version"] + 1)
    else:
        with st.spinner("Première lecture de la base…"):
            full_reload()


@st.cache_data(show_spinner=False)
def load(version: int):
    """Typage des tables pour la version courante des données."""
    events, docs, people, truth, fresh = (store()["frames"][k].copy() for k in snapshot.TABLES)
    events["occurred_at"] = pd.to_datetime(events["occurred_at"], utc=True, format="ISO8601")
    for c in ("started_at", "ended_at"):
        truth[c] = pd.to_datetime(truth[c], utc=True, format="ISO8601")
    docs["monthly_fee"] = pd.to_numeric(docs["monthly_fee"]).astype(float)
    people["hourly_cost"] = pd.to_numeric(people["hourly_cost"]).astype(float)
    return events, docs, people, truth, fresh


@st.cache_data(show_spinner="Reconstitution des sessions…")
def sessions_for(events: pd.DataFrame, docs, people, gap: float, tail: float) -> pd.DataFrame:
    return enrich(compute_sessions(events, gap, tail), docs, people)


@st.cache_data(show_spinner="Calibration…")
def calibration_grid_cached(ev_cal, t, docs, people):
    return calibration_grid(ev_cal, t, docs, people, [3, 4, 5, 6, 8, 10, 12, 15, 20], [0, 1, 2, 3, 5])


ensure_loaded()
DATA = store()
events, docs, people, truth, fresh = load(DATA["version"])
offline_reason = DATA["error"] or ("mode hors ligne forcé" if snapshot.forced_offline() else None)

if "sync_before" in st.session_state:  # retour de synchronisation : on annonce ce qui est arrivé
    new = int((events["dataset"] == "real").sum()) - st.session_state.pop("sync_before")
    st.session_state.pop("sync_report", None)
    st.toast(f"{new} nouvelle{'s' if new > 1 else ''} action{'s' if new > 1 else ''} intégrée{'s' if new > 1 else ''}"
             if new > 0 else "Aucune nouvelle action pour l'instant : le journal Google peut avoir une minute de retard.")
    if new > 0:
        latest = events.loc[events["dataset"] == "real", "occurred_at"].max()
        st.session_state["jump_to_latest"] = latest

# ---------------------------------------------------------------- barre latérale
def run_sync() -> None:
    with st.status("Lecture de l'activité Google Drive…", expanded=False) as status:
        try:
            from doctime.pipeline import sync
            report = sync()  # incrémental : repart du curseur de chaque source
        except Exception as exc:  # pas d'identifiants, réseau coupé… : on le dit, sans casser le dashboard
            status.update(label=f"Synchronisation impossible : {exc}", state="error")
            return
        status.update(label="Lecture des nouvelles actions…", state="running")
        try:
            recent_reload()
        except Exception as exc:
            status.update(label=f"Base injoignable : {exc}", state="error")
            return
        status.update(label="Synchronisation terminée", state="complete")
    st.session_state["sync_before"] = int((events["dataset"] == "real").sum())
    st.session_state["sync_report"] = report
    st.rerun()


with st.sidebar:
    if st.button("Synchroniser maintenant", type="primary", width="stretch", disabled=snapshot.forced_offline(),
                 help="Relit l'activité Google Drive depuis la dernière synchronisation. Une modification apparaît en général en moins d'une minute."):
        run_sync()
    html(ui.side_label("Données"))
    mode = st.segmented_control("Source", ["Réelles", "Simulées", "Tout"], default="Tout", label_visibility="collapsed",
                                help="Simulées : trois semaines d'historique générées pour la démo, car on ne peut pas antidater de vraies actions Google.")
    mode = mode or "Tout"
    datasets = {"Réelles": ["real"], "Simulées": ["synthetic"], "Tout": ["real", "synthetic"]}[mode]
    first_day = date.fromisoformat(DEFAULT_PERIOD_START) if DEFAULT_PERIOD_START else date.today() - timedelta(days=21)
    period = st.date_input("Période", (first_day, date.today()), format="DD/MM/YYYY")
    all_people = sorted(people["person"])
    chosen = st.multiselect("Personnes", all_people, default=all_people, placeholder="Choisir des personnes")

    html(ui.side_label("Affichage"))
    tz = st.selectbox("Fuseau horaire", ["Europe/Paris", "Asia/Jerusalem", "America/New_York", "Asia/Tokyo"])
    min_conf = st.select_slider("Confiance minimum", ["low", "medium", "high"], value="low", format_func=CONF_LABEL.get,
                                help="Faible : simple lecture. Moyenne : au moins une modification. Haute : travail soutenu.")
    target = st.slider("Objectif de marge", 0, 50, 20, format="%d %%",
                       help="Marge visée par client. Sert aux statuts (Rentable, Sous l'objectif) et au calcul du seuil dans Scénarios.") / 100
    anonymous = st.toggle("Mode confidentialité", help="Affiche les rôles au lieu des noms : on pilote la rentabilité, pas les individus.")

    with st.expander("Réglages de l'algorithme"):
        gap = st.slider("Pause maximale dans une session", 3, 30, DEFAULT_GAP_MIN, format="%d min",
                        help="Au-delà, on considère que la personne a arrêté de travailler sur le document.")
        tail = st.slider("Temps crédité après la dernière action", 0, 10, DEFAULT_TAIL_MIN, format="%d min")
        st.caption(f"Valeurs par défaut ({DEFAULT_GAP_MIN} et {DEFAULT_TAIL_MIN} min) calibrées sur des données réelles : voir l'onglet Précision.")

    labels = {"admin_audit": "Journal d'audit", "drive_activity": "Drive Activity"}
    lines = []
    at = DATA["at"].tz_convert(tz).strftime("%d/%m à %H:%M") if DATA["at"] is not None else "—"
    if offline_reason:
        lines.append(f"<b>Hors ligne</b> : instantané du {at}")
    elif DATA["origin"] == "snapshot":
        lines.append(f"Données de l'instantané local du <b>{at}</b>")
    if not fresh.empty:
        synced = pd.to_datetime(fresh["synced"].iloc[0], utc=True).tz_convert(tz)
        lines.append(f"Dernière synchro : <b>{synced:%d/%m à %H:%M}</b>")
        lines += [f"{labels.get(r.source, r.source)} : <b>{r.n:,}</b> événements".replace(",", "\u202f") for r in fresh.itertuples()]
    lines.append("Les actions vues par les deux sources sont fusionnées.")
    if DATA["timing"]:
        lines.append("Dernière lecture : " + ", ".join(f"{k} {v:.1f} s".replace(".", ",") for k, v in DATA["timing"].items()))
    html(f'<div class="side-foot">{"<br>".join(lines)}</div>')
    if st.button("Tout recharger depuis la base", type="tertiary", disabled=snapshot.forced_offline(),
                 help="Relit toute la base (lent sur un réseau éloigné). Le bouton Synchroniser suffit au quotidien."):
        with st.spinner("Lecture complète de la base…"):
            full_reload()
        st.rerun()

if anonymous:
    name_to_role = dict(zip(people["person"], people["role"], strict=True))
    people = people.assign(person=people["role"])
    chosen = [name_to_role.get(p, p) for p in chosen]
    all_people = sorted(people["person"])

dates = list(period) if isinstance(period, (tuple, list)) else [period]
start, end = (dates[0], dates[-1]) if dates else (date.today() - timedelta(days=21), date.today())

ev = events[events["dataset"].isin(datasets)]
all_s = sessions_for(ev, docs, people, gap, tail)
local_day = all_s["started_at"].dt.tz_convert(tz).dt.date
in_scope = all_s["person"].isin(chosen) & (local_day >= start) & (local_day <= end)
s = all_s[in_scope & (all_s["confidence"].map(RANK) >= RANK[min_conf])]

# ---------------------------------------------------------------- en-tête
pills = [("", {"Réelles": "Données réelles", "Simulées": "Données simulées", "Tout": "Réelles + simulées"}[mode])]
if offline_reason:
    pills.append(("warn", "Hors ligne · dernier instantané"))
elif not fresh.empty:
    pills.append(("", f"Synchronisé le {pd.to_datetime(fresh['synced'].iloc[0], utc=True).tz_convert(tz):%d/%m à %H:%M}"))
html(ui.topbar(f"Espace « {SHARED_DRIVE_NAME} » · Google Workspace", pills))

if s.empty:
    html(ui.hero("Aucune activité sur cette sélection",
                 "Élargissez la période, ajoutez des personnes ou baissez la confiance minimum dans le panneau de gauche."))
    st.stop()

covered = s["started_at"].dt.tz_convert(tz).dt.date
days = (covered.max() - covered.min()).days + 1  # honoraires proratisés sur les jours réellement couverts
pnl = client_pnl(s, days)
billed = pnl.dropna(subset=["honoraires_periode"])
total_h = s["hours"].sum()
margin = billed["marge"].sum()
fees = billed["honoraires_periode"].sum()
billable = 1 - s[s["client"].isin(NON_BILLABLE)]["hours"].sum() / total_h
high = s.loc[s["confidence"] == "high", "hours"].sum() / total_h

html(ui.hero("Où part le temps de l'équipe ?",
             f"Reconstitué à partir de l'activité Google Drive, sans feuille de temps. Du {covered.min():%d/%m} au {covered.max():%d/%m} "
             f"({days} jour{'s' if days > 1 else ''}), {s['person'].nunique()} personne{'s' if s['person'].nunique() > 1 else ''}, "
             f"{s['file_id'].nunique()} documents."))
html(ui.kpis([
    ui.kpi("Temps tracé", ui.hours(total_h), f"{len(s)} sessions de travail"),
    ui.kpi("Coût d'équipe", ui.eur(s["cost"].sum()), "heures × coût complet horaire"),
    ui.kpi("Marge brute", ui.signed_eur(margin), f"{ui.pct(margin / fees if fees else None)} des honoraires, avant temps interne", tone="accent"),
    ui.kpi("Temps facturable", ui.pct(billable), "hors interne et non rattaché"),
    ui.kpi("Fiabilité", ui.pct(high), "du temps en confiance haute"),
]))

steps = agency_pnl(s, pnl)  # compte de résultat : onglet Clients, rapport et assistant
fc_base = all_s[all_s["person"].isin(chosen) & (all_s["confidence"].map(RANK) >= RANK[min_conf])]
fc, series = forecast(fc_base, tz)  # prévision : onglet Prévision et contexte de l'assistant

tabs = st.tabs(["Synthèse", "Assistant", "Clients", "Prévision", "Scénarios", "Équipe", "Documents", "Chronologie", "Précision"])

# ---------------------------------------------------------------- synthèse
with tabs[0]:
    left, right = st.columns([1.15, 1], gap="large")
    with left:
        html(ui.section("Ce qu'il faut retenir", "Calculé automatiquement sur la période et les filtres choisis."))
        found = insights(s, pnl, fc)
        html("".join(ui.insight(i["kind"], i["kicker"], i["title"], i["text"]) for i in found))
        period_label = f"Du {covered.min():%d/%m/%Y} au {covered.max():%d/%m/%Y}"
        commentary = st.session_state.get("commentary")
        if assistant.api_key():
            with st.container(border=True):
                html(ui.card_title("Commentaire du mois", "Rédigé par l'IA à partir des chiffres affichés, puis ajouté au rapport téléchargeable."))
                if st.button("Rédiger le commentaire avec l'IA", icon=":material/edit_note:", key="write_commentary"):
                    try:
                        with st.spinner("Rédaction…"):
                            commentary = st.write_stream(assistant.ask(assistant.COMMENTARY, assistant.build_context(s, pnl, fc, tz, days), []))
                        st.session_state["commentary"] = commentary
                    except Exception as exc:
                        st.error(f"L'assistant ne répond pas pour l'instant : {exc}")
                elif commentary:
                    st.markdown(commentary)
        rapport = report.render(f"Espace « {SHARED_DRIVE_NAME} »", period_label, [
            ("Temps tracé", ui.hours(total_h), f"{len(s)} sessions"), ("Coût d'équipe", ui.eur(s["cost"].sum()), "heures × coût horaire"),
            ("Marge brute", ui.signed_eur(margin), f"{ui.pct(margin / fees if fees else None)} des honoraires"),
            ("Temps facturable", ui.pct(billable), "hors interne")], billed, fc, found, target, commentary, steps)
        st.download_button("Télécharger le rapport de rentabilité", rapport.encode("utf-8"), f"rapport-rentabilite-{covered.max():%Y-%m-%d}.html",
                           "text/html", icon=":material/description:", help="Une page HTML à envoyer ou à imprimer en PDF depuis le navigateur.")
    with right:
        html(ui.section("Répartition du temps", "Heures passées par client, et part du total."))
        by_client = s.groupby("client", as_index=False)["hours"].sum().sort_values("hours", ascending=False)
        by_client["label"] = [f"{ui.hours(h)} · {ui.pct(h / total_h)}" for h in by_client["hours"]]
        scale = ui.client_scale(s["client"])
        base = alt.Chart(by_client).encode(y=alt.Y("client:N", sort=list(by_client["client"]), title=None, axis=alt.Axis(labelFontSize=13, labelColor=ui.INK)))
        bars = base.mark_bar(height=22).encode(
            x=alt.X("hours:Q", title=None, axis=None, scale=alt.Scale(domainMax=by_client["hours"].max() * 1.45)),
            color=alt.Color("client:N", scale=scale, legend=None),
            tooltip=[alt.Tooltip("client:N", title="Client"), alt.Tooltip("label:N", title="Temps")])
        text = base.mark_text(align="left", dx=8, fontSize=12.5, color=ui.MUTED).encode(x="hours:Q", text="label:N")
        with st.container(border=True):
            chart((bars + text).properties(height=46 * len(by_client) + 10))
        html(ui.section("Jour après jour", "Mêmes couleurs que ci-dessus."))
        daily = s.assign(jour=local_naive(s["started_at"], tz).dt.normalize()).groupby(["jour", "client"], as_index=False)["hours"].sum()
        with st.container(border=True):
            chart(alt.Chart(daily).mark_bar(cornerRadiusEnd=0, width={"band": 0.7}).encode(
                x=alt.X("yearmonthdate(jour):O", title=None, axis=alt.Axis(format="%d/%m", labelAngle=0, labelOverlap=True)),
                y=alt.Y("hours:Q", title="heures", stack="zero"),
                color=alt.Color("client:N", scale=scale, legend=None),
                order=alt.Order("client:N"),
                tooltip=[alt.Tooltip("jour:T", title="Jour", format="%d/%m"), alt.Tooltip("client:N", title="Client"),
                         alt.Tooltip("hours:Q", title="Heures", format=".1f")]).properties(height=230))

# ---------------------------------------------------------------- assistant
with tabs[1]:
    html(ui.section("Posez une question à vos données",
                    "Les réponses s'appuient uniquement sur les chiffres de ce tableau de bord, avec les filtres choisis. "
                    "Seuls des totaux sont envoyés au modèle : jamais le contenu des documents."))
    if not assistant.api_key():
        st.info("Ajoutez GEMINI_API_KEY dans le fichier .env pour activer l'assistant.")
    else:
        history = st.session_state.setdefault("chat", [])
        worst = billed.sort_values("marge").iloc[0] if not billed.empty else None
        suggestions = [f"Pourquoi {worst['client']} perd-il de l'argent ?" if worst is not None and worst["marge"] < 0
                       else "Quel client est le moins rentable, et pourquoi ?", *assistant.SUGGESTIONS[1:]]
        picked = None
        cols = st.columns(2)
        for i, q in enumerate(suggestions):
            if cols[i % 2].button(q, width="stretch", key=f"suggest_{i}", icon=":material/arrow_outward:"):
                picked = q
        question = st.chat_input("Par exemple : combien d'heures Lea a-t-elle passées sur Bright Meridian ?") or picked
        avatars = {"user": ":material/person:", "assistant": ":material/insights:"}
        for m in history:
            with st.chat_message(m["role"], avatar=avatars[m["role"]]):
                st.markdown(m["content"])
        if question:
            with st.chat_message("user", avatar=avatars["user"]):
                st.markdown(question)
            with st.chat_message("assistant", avatar=avatars["assistant"]):
                try:
                    context = assistant.build_context(s, pnl, fc, tz, days)
                    with st.spinner("Analyse des chiffres…"):
                        answer = st.write_stream(assistant.ask(question, context, history))
                except Exception as exc:  # clé invalide, quota, réseau : le reste du dashboard continue de marcher
                    answer = None
                    st.error(f"L'assistant ne répond pas pour l'instant : {exc}")
            if answer:
                history += [{"role": "user", "content": question}, {"role": "assistant", "content": answer}]
        c1, c2 = st.columns([3, 1], vertical_alignment="center")
        with c1.expander("Voir exactement ce que reçoit l'IA"):
            st.caption("Des totaux, jamais le contenu des documents. En mode confidentialité, les noms sont remplacés par les rôles.")
            st.code(assistant.build_context(s, pnl, fc, tz, days), language=None, wrap_lines=True)
        if history:
            c2.button("Effacer la conversation", on_click=lambda: st.session_state.pop("chat", None), width="stretch")

# ---------------------------------------------------------------- clients
with tabs[2]:
    html(ui.section("Rentabilité par client",
                    "Les honoraires du contrat ramenés à la période, face au coût réel du temps passé. "
                    "La jauge montre la part des honoraires consommée par l'équipe."))
    if billed.empty:
        st.info("Aucun client facturé sur cette sélection.")
    else:
        html('<div class="grid">' + "".join(
            ui.client_card(r.client, r.marge, r.marge_pct, r.heures, r.cout, r.honoraires_periode, target) for r in billed.itertuples()) + "</div>")
        wf, running = [], 0.0
        for i, x in enumerate(steps):  # cascade : chaque barre part de la fin de la précédente
            lo, hi = (0.0, x["montant"]) if x["type"] == "total" else (running, running + x["montant"])
            running = hi
            color = (ui.PRIMARY if x["montant"] >= 0 else ui.NEGATIVE) if x["type"] == "total" else "#E8A3B0"
            wf.append({"ordre": i, "etape": x["etape"], "bas": min(lo, hi), "haut": max(lo, hi), "fin": hi,
                       "label": ui.signed_eur(x["montant"]) if x["type"] == "delta" else ui.eur(x["montant"]), "couleur": color})
        wf = pd.DataFrame(wf)
        with st.container(border=True):
            contrib = steps[-1]["montant"]
            html(ui.card_title("Du chiffre d'affaires à la marge", f"Sur la période, avant frais généraux (loyer, outils). Marge contributive : "
                               f"{ui.signed_eur(contrib)}, soit {ui.pct(contrib / steps[0]['montant'] if steps[0]['montant'] else None)} des honoraires."))
            order = list(wf["etape"])
            base = alt.Chart(wf).encode(x=alt.X("etape:N", sort=order, title=None, axis=alt.Axis(labelAngle=0, labelFontSize=12.5, labelColor=ui.INK)))
            bars = base.mark_bar(size=64, cornerRadius=4).encode(
                y=alt.Y("bas:Q", title=None, axis=alt.Axis(labelExpr="replace(format(datum.value, ',.0f'), regexp(',', 'g'), '\u202f') + ' €'")),
                y2="haut:Q", color=alt.Color("couleur:N", scale=None), tooltip=[alt.Tooltip("etape:N", title="Étape"), alt.Tooltip("label:N", title="Montant")])
            labels = base.mark_text(dy=-9, fontSize=12.5, fontWeight=600, color=ui.INK).encode(y="haut:Q", text="label:N")
            chart((bars + labels).properties(height=300))
        long = pd.concat([billed.assign(mesure="Honoraires", euros=billed["honoraires_periode"]),
                          billed.assign(mesure="Coût équipe", euros=billed["cout"])])
        long["label"] = long["euros"].map(ui.eur)
        order = list(billed.sort_values("marge")["client"])
        base = alt.Chart(long).encode(
            y=alt.Y("client:N", sort=order, title=None, axis=alt.Axis(labelFontSize=13, labelColor=ui.INK)),
            yOffset=alt.YOffset("mesure:N", sort=["Honoraires", "Coût équipe"], scale=alt.Scale(paddingInner=0.15)))
        with st.container(border=True):
            html(ui.card_title("Honoraires et coût, côte à côte", "Quand la barre violette dépasse la grise, le client coûte plus qu'il ne rapporte."))
            chart((base.mark_bar().encode(
                x=alt.X("euros:Q", title=None, axis=None, scale=alt.Scale(domainMax=long["euros"].max() * 1.25)),
                color=alt.Color("mesure:N", scale=alt.Scale(domain=["Honoraires", "Coût équipe"], range=[ui.BEFORE, ui.PRIMARY]),
                                legend=alt.Legend(title=None)),
                tooltip=[alt.Tooltip("client:N", title="Client"), alt.Tooltip("mesure:N", title="Mesure"), alt.Tooltip("label:N", title="Montant")])
                + base.mark_text(align="left", dx=6, fontSize=12, color=ui.MUTED).encode(x="euros:Q", text="label:N")
            ).properties(height=64 * len(billed) + 30))
        with st.expander("Voir le détail en tableau"):
            st.dataframe(pnl, hide_index=True, width="stretch", column_config={
                "client": "Client", "heures": st.column_config.NumberColumn("Heures", format="%.1f h"),
                "cout": st.column_config.NumberColumn("Coût", format="%.0f €"),
                "honoraires_mensuels": st.column_config.NumberColumn("Honoraires / mois", format="%.0f €"),
                "honoraires_periode": st.column_config.NumberColumn("Honoraires période", format="%.0f €"),
                "marge": st.column_config.NumberColumn("Marge", format="%.0f €"),
                "marge_pct": st.column_config.NumberColumn("Marge %", format="percent")})
        html(ui.note(f"Honoraires proratisés sur les {days} jour(s) couverts par les données. "
                     "Coût = heures × coût complet horaire (salaire et charges) de chaque personne."))

# ---------------------------------------------------------------- prévision
with tabs[3]:
    html(ui.section("Où en sera-t-on à la fin du mois ?",
                    "Projection au rythme moyen observé, jour ouvré par jour ouvré. "
                    "Les honoraires sont ramenés à la période suivie, pour comparer à périmètre égal."))
    if fc.empty:
        st.info("Pas assez de données ce mois-ci pour projeter.")
    else:
        meta = fc.attrs
        over = fc["date_depassement"].notna().sum()
        html(ui.kpis([
            ui.kpi("Marge projetée fin de mois", ui.signed_eur(fc["marge_projetee"].sum()),
                   f"{ui.pct(fc['marge_projetee'].sum() / fc['honoraires'].sum())} des honoraires", tone="accent"),
            ui.kpi("Coût projeté", ui.eur(fc["cout_projete"].sum()), f"dont {ui.eur(fc['cout'].sum())} déjà engagés"),
            ui.kpi("Jours ouvrés restants", str(meta["remaining"]), f"jusqu'au {meta['month_end']:%d/%m}"),
            ui.kpi("Clients en dépassement", f"{over} sur {len(fc)}", "honoraires épuisés avant la fin du mois",
                   tone="neg" if over else "pos"),
        ]))
        html('<div class="grid">' + "".join(
            ui.forecast_card(r.client, r.marge_projetee, r.marge_projetee_pct, r.cout, r.cout_projete, r.honoraires, r.date_depassement, target)
            for r in fc.itertuples()) + "</div>")
        with st.container(border=True):
            pick = st.selectbox("Client", list(fc["client"]), key="fc_client", help="Classés du plus à risque au plus confortable.")
            row = fc.set_index("client").loc[pick]
            html(ui.card_title(f"Coût cumulé de {pick} sur le mois",
                               f"Rythme actuel : {ui.eur(row['rythme_jour'])} par jour ouvré. Ligne grise : honoraires de la période suivie."))
            html(f'<div class="legend"><span><i style="background:{ui.client_color(pick)}"></i>Réel</span>'
                 f'<span><i style="background:repeating-linear-gradient(90deg,{ui.client_color(pick)} 0 5px,transparent 5px 8px)"></i>Projection</span></div>')
            ser = series[series["client"] == pick].assign(jour=lambda d: pd.to_datetime(d["jour"]))
            ser["label"] = ser["cout_cumule"].map(ui.eur)
            color = ui.client_color(pick)
            x = alt.X("jour:T", title=None, axis=alt.Axis(format="%d/%m", labelAngle=0, tickCount="day", labelOverlap=True))
            y_max = max(ser["cout_cumule"].max(), row["honoraires"]) * 1.15
            y = alt.Y("cout_cumule:Q", title=None, scale=alt.Scale(domain=[0, y_max]),
                      axis=alt.Axis(labelExpr="replace(format(datum.value, ',.0f'), regexp(',', 'g'), '\u202f') + ' €'"))
            real = ser[ser["type"] == "Réel"]
            proj = ser[ser["type"] == "Projection"]
            tip = [alt.Tooltip("jour:T", title="Jour", format="%d/%m"), alt.Tooltip("type:N", title="Série"),
                   alt.Tooltip("label:N", title="Coût cumulé")]
            layers = [
                alt.Chart(real).mark_area(color=color, opacity=0.08, interpolate="monotone").encode(x=x, y=y),
                alt.Chart(real).mark_line(color=color, strokeWidth=2.5, interpolate="monotone").encode(x=x, y=y, tooltip=tip),
                alt.Chart(proj).mark_line(color=color, strokeWidth=2.5, strokeDash=[6, 5]).encode(x=x, y=y, tooltip=tip),
                alt.Chart(pd.DataFrame({"y": [row["honoraires"]], "t": [f"Honoraires : {ui.eur(row['honoraires'])}"]}))
                .mark_rule(color=ui.SUBTLE, strokeWidth=1.5).encode(y="y:Q"),
                alt.Chart(pd.DataFrame({"y": [row["honoraires"]], "t": [f"Honoraires : {ui.eur(row['honoraires'])}"],
                                        "x": [ser["jour"].min()]}))
                .mark_text(align="left", dy=-9, fontSize=12, color=ui.MUTED).encode(x="x:T", y="y:Q", text="t:N"),
                alt.Chart(pd.DataFrame({"x": [pd.Timestamp(meta["as_of"])]}))
                .mark_rule(color=ui.LINE, strokeWidth=1.5, strokeDash=[2, 3]).encode(x="x:T"),
            ]
            if row["date_depassement"] is not None:
                hit = ser[ser["jour"].dt.date >= row["date_depassement"]].iloc[[0]]
                hit = hit.assign(t=f"Dépassement le {row['date_depassement']:%d/%m}")
                layers += [alt.Chart(hit).mark_point(filled=True, size=90, color=ui.NEGATIVE).encode(x="jour:T", y="cout_cumule:Q"),
                           alt.Chart(hit).mark_text(align="right", dx=-10, dy=-10, fontSize=12.5, fontWeight=600, color=ui.NEGATIVE)
                           .encode(x="jour:T", y="cout_cumule:Q", text="t:N")]
            chart(alt.layer(*layers).properties(height=320))
        html(ui.note(f"Rythme calculé sur {meta['elapsed']} jour(s) ouvré(s) observé(s) depuis le {meta['first']:%d/%m}. "
                     "La projection ignore la période choisie à gauche : elle porte toujours sur le mois en cours."))

# ---------------------------------------------------------------- scénarios
with tabs[4]:
    html(ui.section("Et si… ? Tester une décision avant de la prendre",
                    "Choisissez un client et ajustez les leviers : l'impact sur la marge est recalculé à partir du temps réellement passé."))
    options = list(billed.sort_values("marge")["client"])
    if not options:
        st.info("Aucun client facturé sur cette sélection.")
    else:
        ctrl, res = st.columns([1, 1.65], gap="large")
        with ctrl, st.container(border=True):
            html(ui.card_title("Leviers"))
            client = st.selectbox("Client", options, help="Classés du moins au plus rentable.")
            fee_change = st.slider("Renégocier les honoraires", -20, 50, 10, format="%d %%") / 100
            time_cut = st.slider("Réduire le temps passé", 0, 50, 0, format="%d %%",
                                 help="Par exemple en automatisant le reporting ou en cadrant mieux le périmètre.") / 100
            html(ui.card_title("Réaffecter du travail", "Confier une partie des heures à une personne moins chère, ou plus experte."))
            team = sorted(s.loc[s["client"] == client, "person"].unique())
            a, b = st.columns(2)
            t_from = a.selectbox("De", ["—"] + team)
            t_to = b.selectbox("Vers", ["—"] + all_people)
            share = st.slider("Part transférée", 0, 100, 50, format="%d %%", disabled=t_from == "—" or t_to == "—") / 100
        costs = dict(zip(people["person"], people["hourly_cost"], strict=True))
        r = scenario(s, client, days, costs, fee_change, time_cut,
                     None if t_from == "—" else t_from, None if t_to == "—" else t_to, share)
        with res:
            after_pct = r["after_margin"] / r["after_fee"] if r["after_fee"] else None
            before_pct = r["before_margin"] / r["before_fee"] if r["before_fee"] else None
            html(ui.kpis([
                ui.kpi("Marge aujourd'hui", ui.signed_eur(r["before_margin"]), f"{ui.pct(before_pct)} sur la période",
                       tone="neg" if r["before_margin"] < 0 else ""),
                ui.kpi("Marge après décision", ui.signed_eur(r["after_margin"]), f"{ui.pct(after_pct)} sur la période",
                       tone="neg" if r["after_margin"] < 0 else "pos"),
                ui.kpi("Impact par mois", ui.signed_eur(r["delta_month"]), f"{ui.signed_eur(r['delta_year'])} sur 12 mois", tone="accent"),
            ]))
            be = break_even(r["before_fee"], r["before_cost"], target)
            if be["reached"]:
                html(ui.insight("pos", "Objectif de marge", f"{client} dépasse déjà l'objectif de {ui.pct(target)}",
                                "Aucun levier n'est nécessaire pour l'atteindre ; les scénarios montrent la marge supplémentaire possible."))
            else:
                html(ui.insight("pri", f"Pour atteindre {ui.pct(target)} de marge",
                                f"Renégocier de {ui.pct(be['fee_increase'], signed=True)}, ou réduire le temps passé de {ui.pct(be['time_cut'])}",
                                "Ou un mélange des deux. Calculé sur le temps réellement passé pendant la période."))
            if days < 7:
                html(ui.note(f"Période courte ({days} jour(s)) : l'extrapolation au mois et à l'année est indicative.", warn=True))
            hb = pd.DataFrame([{"personne": p, "scénario": "Avant", "heures": h} for p, h in r["hours_before"].items()]
                              + [{"personne": p, "scénario": "Après", "heures": h} for p, h in r["hours_after"].items()])
            with st.container(border=True):
                html(ui.card_title(f"Heures sur {client}, avant et après", "Par personne, sur la période."))
                chart(alt.Chart(hb).mark_bar().encode(
                    y=alt.Y("personne:N", title=None, axis=alt.Axis(labelFontSize=13, labelColor=ui.INK), scale=alt.Scale(paddingInner=0.3)),
                    yOffset=alt.YOffset("scénario:N", sort=["Avant", "Après"], scale=alt.Scale(paddingInner=0.15)),
                    x=alt.X("heures:Q", title="heures"),
                    color=alt.Color("scénario:N", sort=["Avant", "Après"], scale=alt.Scale(range=[ui.BEFORE, ui.PRIMARY]), legend=alt.Legend(title=None)),
                    tooltip=[alt.Tooltip("personne:N", title="Personne"), alt.Tooltip("scénario:N", title="Scénario"),
                             alt.Tooltip("heures:Q", title="Heures", format=".1f")]).properties(height=64 * max(hb["personne"].nunique(), 1) + 60))

# ---------------------------------------------------------------- équipe
with tabs[5]:
    html(ui.section("Qui travaille sur quoi", "Le temps de chaque personne, réparti par client. Le mode confidentialité remplace les noms par les rôles."))
    roles = dict(zip(people["person"], people["role"], strict=True))
    occupancy = utilization(s, tz)
    cards = []
    for person, g in s.groupby("person"):
        bill = 1 - g.loc[g["client"].isin(NON_BILLABLE), "hours"].sum() / g["hours"].sum()
        top = g[~g["client"].isin(NON_BILLABLE)].groupby("client")["hours"].sum()
        cards.append(ui.person_card(person, "" if anonymous else roles.get(person, ""), g["hours"].sum(), bill, g["cost"].sum(),
                                    top.idxmax() if not top.empty else "—", occupancy.get(person)))
    html('<div class="grid">' + "".join(cards) + "</div>")
    html(ui.note("Occupation : heures tracées sur Drive rapportées à 7 h par jour ouvré. Les réunions et les mails n'y figurent pas encore."))
    scale = ui.client_scale(s["client"])
    c1, c2 = st.columns([1, 1], gap="medium")
    with c1, st.container(border=True):
        html(ui.card_title("Temps par client", "Heures de chaque personne, réparties par client."))
        pc = s.groupby(["person", "client"], as_index=False)["hours"].sum()
        chart(alt.Chart(pc).mark_bar(height=24, cornerRadiusEnd=0).encode(
            y=alt.Y("person:N", title=None, axis=alt.Axis(labelFontSize=13, labelColor=ui.INK)), x=alt.X("hours:Q", title="heures"),
            color=alt.Color("client:N", scale=scale, legend=alt.Legend(title=None, columns=2)), order=alt.Order("client:N"),
            tooltip=[alt.Tooltip("person:N", title="Personne"), alt.Tooltip("client:N", title="Client"),
                     alt.Tooltip("hours:Q", title="Heures", format=".1f")]).properties(height=60 * pc["person"].nunique() + 40))
    with c2, st.container(border=True):
        html(ui.card_title("À quelle heure l'équipe travaille", f"Heures cumulées par tranche horaire ({tz})."))
        heat = s.assign(heure=s["started_at"].dt.tz_convert(tz).dt.hour).groupby(["person", "heure"], as_index=False)["hours"].sum()
        chart(alt.Chart(heat).mark_rect(cornerRadius=3, stroke=ui.SURFACE, strokeWidth=2).encode(
            x=alt.X("heure:O", title=None, axis=alt.Axis(labelExpr="datum.value + 'h'", labelAngle=0)),
            y=alt.Y("person:N", title=None, axis=alt.Axis(labelFontSize=13, labelColor=ui.INK)),
            color=alt.Color("hours:Q", title="heures", scale=alt.Scale(range=["#F1EBFE", ui.PRIMARY]), legend=None),
            tooltip=[alt.Tooltip("person:N", title="Personne"), alt.Tooltip("heure:O", title="Heure"),
                     alt.Tooltip("hours:Q", title="Heures", format=".1f")]).properties(height=60 * heat["person"].nunique() + 40))

# ---------------------------------------------------------------- documents
with tabs[6]:
    html(ui.section("Document par document",
                    "Chaque document est rattaché à un client par son dossier, par un partage avec le domaine du client, ou par son titre."))
    s_docs = s.assign(format=s["mime_type"].map(KIND).fillna("Autre"), rattache=s["attribution"].map(ATTRIBUTION).fillna("Non rattaché"))
    d = s_docs.groupby(["document", "client", "format", "rattache", "web_url"], dropna=False).agg(
        heures=("hours", "sum"), cout=("cost", "sum"), personnes=("person", lambda x: ", ".join(sorted(set(x)))),
        sessions=("file_id", "size"), derniere=("ended_at", "max")).reset_index().sort_values("heures", ascending=False)
    d["derniere"] = d["derniere"].dt.tz_convert(tz).dt.strftime("%d/%m %H:%M")
    query = st.text_input("Rechercher", placeholder="Nom de document, client ou personne", label_visibility="collapsed",
                          icon=":material/search:")
    if query:
        q = query.lower()
        d = d[d[["document", "client", "personnes"]].apply(lambda r: q in " ".join(map(str, r)).lower(), axis=1)]
    if d.empty:
        st.info("Aucun document ne correspond à cette recherche.")
    else:
        st.dataframe(d, hide_index=True, width="stretch", height=min(38 * len(d) + 40, 560),
                     column_order=["document", "client", "heures", "cout", "personnes", "sessions", "format", "rattache", "derniere", "web_url"],
                     column_config={
                         "document": st.column_config.TextColumn("Document", width="large"),
                         "client": "Client",
                         "heures": st.column_config.ProgressColumn("Temps", format="%.1f h", min_value=0, max_value=float(d["heures"].max())),
                         "cout": st.column_config.NumberColumn("Coût", format="%.0f €"),
                         "personnes": st.column_config.TextColumn("Personnes", width="medium"),
                         "sessions": st.column_config.NumberColumn("Sessions", width="small"),
                         "format": st.column_config.TextColumn("Format", width="small"),
                         "rattache": st.column_config.TextColumn(
                             "Rattaché par", help="Dossier, puis partage avec le domaine du client, puis nom du client dans le titre."),
                         "derniere": "Dernière activité",
                         "web_url": st.column_config.LinkColumn("Lien", display_text="Ouvrir")})

# ---------------------------------------------------------------- chronologie
with tabs[7]:
    html(ui.section("La journée, session par session",
                    "Chaque barre est une session de travail reconstituée. Plus elle est pâle, plus la confiance est faible."))
    s_local = s.assign(debut=local_naive(s["started_at"], tz), fin=local_naive(s["ended_at"], tz),
                       confiance=s["confidence"].map(CONF_LABEL))
    c1, c2 = st.columns([1, 3], vertical_alignment="bottom")
    per_day = s_local.groupby(s_local["debut"].dt.date)["hours"].sum()
    busy = per_day[per_day >= 1]
    if "jump_to_latest" in st.session_state:  # après une synchronisation, on montre le jour de la dernière action
        st.session_state["day"] = st.session_state.pop("jump_to_latest").tz_convert(tz).date()
    st.session_state.setdefault("day", (busy if not busy.empty else per_day).index.max())
    day = c1.date_input("Jour", key="day", format="DD/MM/YYYY")
    export = s_local[["person", "client", "document", "debut", "fin", "minutes", "event_count", "edit_count", "confiance", "dataset"]]
    c2.download_button("Exporter toutes les sessions (CSV)", export.to_csv(index=False).encode("utf-8-sig"), "sessions.csv", "text/csv")
    sd = s_local[s_local["debut"].dt.date == day]
    if sd.empty:
        st.info("Aucune session ce jour-là. Choisissez un autre jour.")
    else:
        with st.container(border=True):
            html(ui.card_title(f"{day:%d/%m/%Y}", f"{len(sd)} sessions · {ui.hours(sd['hours'].sum())} · heure de {tz}"))
            chart(alt.Chart(sd).mark_bar(cornerRadius=4, height=22).encode(
                x=alt.X("debut:T", title=None, axis=alt.Axis(format="%H:%M", grid=True, gridColor=ui.LINE)), x2="fin:T",
                y=alt.Y("person:N", title=None, axis=alt.Axis(labelFontSize=13, labelColor=ui.INK)),
                color=alt.Color("client:N", scale=ui.client_scale(s["client"]), legend=alt.Legend(title=None)),
                opacity=alt.Opacity("confidence:N", scale=alt.Scale(domain=["low", "medium", "high"], range=[0.3, 0.6, 1]), legend=None),
                tooltip=[alt.Tooltip("person:N", title="Personne"), alt.Tooltip("client:N", title="Client"),
                         alt.Tooltip("document:N", title="Document"), alt.Tooltip("debut:T", title="Début", format="%H:%M"),
                         alt.Tooltip("minutes:Q", title="Minutes", format=".0f"), alt.Tooltip("edit_count:Q", title="Modifications"),
                         alt.Tooltip("confiance:N", title="Confiance")]).properties(height=62 * sd["person"].nunique() + 40))

# ---------------------------------------------------------------- précision
with tabs[8]:
    html(ui.section("L'outil dit-il vrai ?",
                    "On compare le temps estimé au temps réellement passé, noté session par session pendant les tests, "
                    "puis on cherche le réglage qui colle le mieux."))
    t = truth_frame(truth[truth["dataset"].isin(datasets)], docs, people)
    t_day = t["started_at"].dt.tz_convert(tz).dt.date
    t = t[t["person"].isin(chosen) & (t_day >= start) & (t_day <= end)]
    if t.empty:
        st.info("Pas de temps de référence sur cette sélection. Lancez une simulation ou choisissez les données simulées.")
    else:
        table, sm = accuracy(all_s[in_scope], t)
        err = sm["erreur_pct"]
        bias = sm["biais_pct"] or 0
        bias_text = "l'outil surestime" if bias > 0.005 else "l'outil sous-estime" if bias < -0.005 else "aucun biais notable"
        html(ui.kpis([
            ui.kpi("Temps réel", ui.hours(sm["reel"]), f"{len(t)} sessions de référence"),
            ui.kpi("Temps estimé", ui.hours(sm["estime"]), "par l'outil, sans saisie"),
            ui.kpi("Erreur", ui.pct(err), "écarts par personne et client", tone="accent"),
            ui.kpi("Biais", ui.pct(sm["biais_pct"], signed=True), bias_text),
        ]))
        c1, c2 = st.columns([1, 1], gap="medium")
        with c1, st.container(border=True):
            html(ui.card_title("Estimé et réel, par personne et client"))
            comp = table.assign(ligne=table["person"] + " · " + table["client"]).melt(
                id_vars=["ligne"], value_vars=["reel", "estime"], var_name="mesure", value_name="heures")
            comp["mesure"] = comp["mesure"].map({"reel": "Réel", "estime": "Estimé"})
            chart(alt.Chart(comp).mark_bar().encode(
                y=alt.Y("ligne:N", title=None, axis=alt.Axis(labelFontSize=12, labelColor=ui.INK, labelLimit=220), scale=alt.Scale(paddingInner=0.3)),
                yOffset=alt.YOffset("mesure:N", sort=["Réel", "Estimé"], scale=alt.Scale(paddingInner=0.1)), x=alt.X("heures:Q", title="heures"),
                color=alt.Color("mesure:N", sort=["Réel", "Estimé"], scale=alt.Scale(range=[ui.BEFORE, ui.PRIMARY]), legend=alt.Legend(title=None)),
                tooltip=[alt.Tooltip("ligne:N", title="Ligne"), alt.Tooltip("mesure:N", title="Mesure"),
                         alt.Tooltip("heures:Q", title="Heures", format=".1f")]).properties(height=36 * len(table) + 60))
        with c2, st.container(border=True):
            html(ui.card_title("Quel réglage colle le mieux ?", "Erreur pour chaque couple de réglages. La case encadrée est le réglage actuel."))
            ev_day = ev["occurred_at"].dt.tz_convert(tz).dt.date
            ev_cal = ev[ev["actor_email"].isin(people.loc[people["person"].isin(chosen), "actor_email"]) & (ev_day >= start) & (ev_day <= end)]
            grid = calibration_grid_cached(ev_cal, t, docs, people)
            best = grid.loc[grid["erreur_pct"].idxmin()]
            color = alt.Color("erreur_pct:Q", legend=None,
                              scale=alt.Scale(domain=[0, 0.08, 0.25], range=["#DDF3EA", "#FCF1D6", "#F9D9DF"], clamp=True))
            heat = alt.Chart(grid).mark_rect(cornerRadius=4, stroke=ui.SURFACE, strokeWidth=3).encode(
                x=alt.X("seuil_min:O", title="pause maximale (min)", axis=alt.Axis(labelAngle=0)),
                y=alt.Y("fin_min:O", title="temps de fin (min)", sort="descending"), color=color,
                tooltip=[alt.Tooltip("seuil_min:O", title="Pause max"), alt.Tooltip("fin_min:O", title="Temps de fin"),
                         alt.Tooltip("erreur_pct:Q", title="Erreur", format=".1%")])
            labels = alt.Chart(grid).mark_text(fontSize=11.5, fontWeight=500, color=ui.INK).encode(
                x="seuil_min:O", y=alt.Y("fin_min:O", sort="descending"), text=alt.Text("erreur_pct:Q", format=".0%"))
            current = alt.Chart(pd.DataFrame({"seuil_min": [gap], "fin_min": [tail]})).mark_rect(
                fill=None, stroke=ui.PRIMARY, strokeWidth=2.5, cornerRadius=4).encode(x="seuil_min:O", y=alt.Y("fin_min:O", sort="descending"))
            chart((heat + labels + current).properties(height=34 * grid["fin_min"].nunique() + 50))
        html(ui.insight("pos", "Meilleur réglage",
                        f"Pause de {best['seuil_min']:.0f} min, temps de fin de {best['fin_min']:.0f} min : {ui.pct(best['erreur_pct'])} d'erreur",
                        f"Réglage actuel : {gap} et {tail} min. Un seuil trop petit coupe le vrai travail ; "
                        "trop grand, il compte les pauses comme du travail."))
        with st.expander("Voir le détail en tableau"):
            st.dataframe(table, hide_index=True, width="stretch", column_config={
                "person": "Personne", "client": "Client",
                "estime": st.column_config.NumberColumn("Estimé", format="%.1f h"), "reel": st.column_config.NumberColumn("Réel", format="%.1f h"),
                "ecart": st.column_config.NumberColumn("Écart", format="%+.1f h"), "ecart_pct": st.column_config.NumberColumn("Écart %", format="percent")})

st.write("")
with st.expander("Comment le temps est calculé"):
    st.markdown(
        "1. **Collecte** : journal d'audit Google Workspace (consultations et modifications, avec l'e-mail) et API Drive Activity. "
        "Une action vue par les deux sources n'est comptée qu'une fois.\n"
        "2. **Sessions** : pour chaque personne, une action compte jusqu'à la suivante si l'écart est sous le seuil de pause ; "
        "sinon on crédite un court temps de fin. Changer de document coupe la session : **aucun double comptage**, "
        "et le total ne dépasse jamais le temps écoulé.\n"
        "3. **Client** : déduit du dossier du document, sinon d'un partage avec le domaine du client, sinon du titre. "
        "**Coût** : heures × coût complet horaire.\n"
        "4. **Confiance** : haute = au moins 3 modifications à un rythme soutenu ; moyenne = au moins une modification ; faible = simple lecture.\n"
        "5. **Limites** : lecture sans action, travail hors Drive (réunions, mails), retard du journal d'audit (quelques heures). "
        "Prochaines sources : agenda, mails, outil de tickets."
    )
