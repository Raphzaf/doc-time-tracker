"""Assistant : répond en français aux questions sur le temps et la rentabilité, à partir des chiffres du dashboard.

Principe de sécurité : le modèle ne reçoit que des agrégats déjà calculés (heures, coûts, marges, prévisions),
jamais le contenu des documents, jamais de SQL à exécuter. En mode confidentialité, il ne voit que les rôles.
"""
import os
import re
import time
from collections.abc import Iterator

import pandas as pd

import doctime.config  # noqa: F401  (charge le fichier .env)
from doctime.analytics import NON_BILLABLE, agency_pnl

SYSTEM = """Tu es l'analyste financier intégré à Doc Time Tracker, un outil qui reconstitue le temps passé par une équipe
de consultants sur ses documents Google Drive, et en déduit la rentabilité de chaque client.

Règles :
- Réponds en français, de façon directe, comme un directeur financier qui parle à un dirigeant : 2 à 6 phrases, ou une courte liste.
- Appuie-toi UNIQUEMENT sur les données fournies. Cite les chiffres (heures, euros, pourcentages) au format français : 1 234 €, 12,5 h, 18 %.
- Si les données ne permettent pas de répondre, dis-le en une phrase, et indique quelle donnée manque.
- N'invente jamais un chiffre, une personne ou un client. Ne calcule pas de moyenne que tu ne peux pas vérifier.
- Quand c'est utile, termine par une recommandation concrète, en une phrase, préfixée par « À faire : ».
- Pas de titre, pas d'emoji, pas de préambule."""

SUGGESTIONS = [
    "Pourquoi Nimbus Bedding perd-il de l'argent ?",
    "Quel client sera le plus rentable à la fin du mois ?",
    "Qui passe le plus de temps sur de l'interne ?",
    "Que faut-il renégocier en priorité, et de combien ?",
]

COMMENTARY = ("Rédige le commentaire de gestion de la période pour la direction de l'agence, en 4 à 6 phrases : "
              "d'abord la marge contributive et la marge brute, puis le client le plus à risque avec sa prévision de fin de mois, "
              "puis le poids du temps non facturable. Termine par une recommandation préfixée par « À faire : ».")

_model_cache: dict = {}
RETRYABLE = {429, 500, 502, 503, 504}  # saturation ou panne passagère : on réessaie, puis on change de modèle


def api_key() -> str | None:
    return os.getenv("GEMINI_API_KEY") or None


TIMEOUT_S = 25  # au-delà, on passe au modèle suivant : l'écran ne reste jamais figé


def _client():
    from google import genai
    from google.genai import types
    # Pas d'essais cachés dans la bibliothèque (5 par défaut, avec des attentes croissantes) : c'est ask() qui décide.
    return genai.Client(api_key=api_key(), http_options=types.HttpOptions(
        timeout=TIMEOUT_S * 1000, retry_options=types.HttpRetryOptions(attempts=1)))


def _version(name: str) -> tuple:
    return tuple(int(n) for n in re.findall(r"\d+", name)[:3]) or (0,)


def candidates(client) -> list[str]:
    """Modèles à essayer, dans l'ordre : GEMINI_MODEL, puis les « flash » stables du plus récent au plus ancien,
    puis les « flash-lite », puis le reste de la famille Gemini. Si l'un est saturé, on passe au suivant."""
    if "list" in _model_cache:
        return _model_cache["list"]
    names = []
    for m in client.models.list():
        actions = getattr(m, "supported_actions", None) or []
        if actions and "generateContent" not in actions:
            continue
        names.append(m.name.removeprefix("models/"))
    names = [n for n in names if "gemini" in n and not any(x in n for x in ("image", "tts", "live", "audio", "embedding", "vision"))]
    unstable = ("exp", "preview", "thinking")
    by_version = sorted(names, key=_version, reverse=True)
    # « gemini-2.5-flash », « gemini-3.8-flash » : les modèles rapides généralistes, sans variante (omni, lite, preview…)
    flash = [n for n in by_version if re.fullmatch(r"gemini-\d+(\.\d+)*-flash", n)]
    lite = [n for n in by_version if re.fullmatch(r"gemini-\d+(\.\d+)*-flash-lite", n)]
    rest = [n for n in by_version if n not in flash and n not in lite and "flash" in n and not any(x in n for x in unstable)]
    # Les « flash-lite » d'abord : rapides et recommandés par Google, ils suffisent pour résumer des chiffres.
    # Puis les « flash », du plus récent au plus ancien, puis le reste.
    ordered = ([os.environ["GEMINI_MODEL"]] if os.getenv("GEMINI_MODEL") else []) + lite + flash + rest
    if not ordered:
        raise RuntimeError("Aucun modèle Gemini disponible pour cette clé.")
    _model_cache["list"] = list(dict.fromkeys(ordered))
    return _model_cache["list"]


def pick_model(client) -> str:
    """Le premier modèle à essayer (celui qui a répondu en dernier, s'il y en a un)."""
    if os.getenv("GEMINI_MODEL"):
        return os.environ["GEMINI_MODEL"]
    return _model_cache.get("model") or candidates(client)[0]


def _table(df: pd.DataFrame, cols: dict[str, str], fmt: dict[str, str]) -> str:
    out = df[list(cols)].rename(columns=cols).copy()
    for c, f in fmt.items():
        if c in out:
            out[c] = out[c].map(lambda v, f=f: "—" if pd.isna(v) else format(v, f))
    return out.to_csv(index=False, sep=";")


def build_context(s: pd.DataFrame, pnl: pd.DataFrame, fc: pd.DataFrame | None, tz: str, days: int) -> str:
    """Les chiffres que voit le dashboard, résumés en quelques tableaux compacts."""
    local = s["started_at"].dt.tz_convert(tz)
    total = s["hours"].sum()
    nb = s[s["client"].isin(NON_BILLABLE)]["hours"].sum()
    parts = [
        f"Période analysée : du {local.min():%d/%m/%Y} au {local.max():%d/%m/%Y} ({days} jours). Fuseau : {tz}.",
        f"Total : {total:.1f} h, coût d'équipe {s['cost'].sum():.0f} €, {len(s)} sessions, "
        f"{nb / total:.0%} du temps non facturable (interne ou non rattaché).",
        "Coût = heures × coût complet horaire de la personne. Honoraires de la période = honoraires mensuels × jours / 30.",
        "\n## Compte de résultat de la période (avant frais généraux)",
        "\n".join(f"{r['etape']} : {r['montant']:.0f} €" for r in agency_pnl(s, pnl)),
        "\n## Rentabilité par client sur la période",
        _table(pnl, {"client": "client", "heures": "heures", "cout": "cout_eur", "honoraires_mensuels": "honoraires_mensuels_eur",
                     "honoraires_periode": "honoraires_periode_eur", "marge": "marge_eur", "marge_pct": "marge_pct"},
               {"heures": ".1f", "cout_eur": ".0f", "honoraires_mensuels_eur": ".0f", "honoraires_periode_eur": ".0f",
                "marge_eur": ".0f", "marge_pct": ".0%"}),
        "\n## Temps par personne et par client",
        _table(s.groupby(["person", "role", "client"], dropna=False, as_index=False).agg(heures=("hours", "sum"), cout=("cost", "sum"),
                                                                                       taux=("hourly_cost", "max")),
               {"person": "personne", "role": "role", "client": "client", "heures": "heures", "cout": "cout_eur", "taux": "cout_horaire_eur"},
               {"heures": ".1f", "cout_eur": ".0f", "cout_horaire_eur": ".0f"}),
        "\n## Documents les plus consommateurs (top 12)",
        _table(s.groupby(["document", "client"], as_index=False).agg(heures=("hours", "sum"), cout=("cost", "sum"),
                                                                     personnes=("person", lambda x: ", ".join(sorted(set(x)))))
               .sort_values("heures", ascending=False).head(12),
               {"document": "document", "client": "client", "heures": "heures", "cout": "cout_eur", "personnes": "personnes"},
               {"heures": ".1f", "cout_eur": ".0f"}),
    ]
    if fc is not None and not fc.empty:
        a = fc.attrs
        parts += [
            f"\n## Prévision à fin de mois (au rythme des jours ouvrés observés depuis le {a['first']:%d/%m}, "
            f"{a['remaining']} jours ouvrés restants jusqu'au {a['month_end']:%d/%m} ; honoraires ramenés à la période suivie)",
            _table(fc.assign(depassement=fc["date_depassement"].map(lambda d: "" if d is None else f"{d:%d/%m}")),
                   {"client": "client", "cout": "cout_a_date_eur", "rythme_jour": "cout_par_jour_ouvre_eur", "cout_projete": "cout_projete_eur",
                    "honoraires": "honoraires_eur", "marge_projetee": "marge_projetee_eur", "depassement": "date_depassement_honoraires"},
                   {"cout_a_date_eur": ".0f", "cout_par_jour_ouvre_eur": ".0f", "cout_projete_eur": ".0f", "honoraires_eur": ".0f",
                    "marge_projetee_eur": ".0f"}),
        ]
    return "\n".join(parts)


def ask(question: str, context: str, history: list[dict]) -> Iterator[str]:
    """Réponse en flux (morceau par morceau). history : [{"role": "user"|"assistant", "content": str}]."""
    from google.genai import errors, types
    client = _client()
    contents = [types.Content(role="user", parts=[types.Part(text=f"Données du dashboard :\n\n{context}")]),
                types.Content(role="model", parts=[types.Part(text="Compris. J'utiliserai uniquement ces données.")])]
    for m in history[-8:]:  # les derniers échanges, pour les questions de suivi (« et pour Tom ? »)
        contents.append(types.Content(role="user" if m["role"] == "user" else "model", parts=[types.Part(text=m["content"])]))
    contents.append(types.Content(role="user", parts=[types.Part(text=question)]))
    config = types.GenerateContentConfig(system_instruction=SYSTEM, temperature=0.2, max_output_tokens=4096)
    order = list(dict.fromkeys([pick_model(client), *candidates(client)]))[:3]
    last_error = None
    for model in order:
        for attempt in range(2):  # une saturation passagère se résout souvent en une seconde
            started = False
            try:
                for piece in _answer(client, model, contents, _fast(config, model, attempt)):
                    started = True
                    yield piece
                _model_cache["model"] = model  # on garde celui qui répond
                return
            except errors.APIError as exc:
                if not started and exc.code == 404:  # modèle retiré par Google : on passe au suivant
                    last_error = exc
                    break
                if started or (exc.code not in RETRYABLE and not (exc.code == 400 and attempt == 0)):
                    raise
                last_error = exc
                if attempt == 0:
                    time.sleep(1.5)
            except Exception as exc:  # délai dépassé, réseau : pas de second essai, modèle suivant
                if started:
                    raise
                last_error = exc
                break
    raise RuntimeError(f"Gemini ne répond pas sur les modèles essayés ({', '.join(order)}). Réessayez dans un instant. "
                       f"Dernière erreur : {last_error}")


def _fast(config, model: str, attempt: int):
    """Réflexion réduite au minimum : ces réponses sont des synthèses de chiffres, pas des raisonnements longs.
    Au second essai, on retire ce réglage au cas où le modèle le refuserait."""
    from google.genai import types
    if attempt > 0:
        return config
    major = _version(model)[0]
    thinking = types.ThinkingConfig(thinking_level="LOW") if major >= 3 else types.ThinkingConfig(thinking_budget=0)
    return config.model_copy(update={"thinking_config": thinking})


def _answer(client, model, contents, config) -> Iterator[str]:
    got_text = False
    for chunk in client.models.generate_content_stream(model=model, contents=contents, config=config):
        if chunk.text:
            got_text = True
            yield chunk.text
    if not got_text:  # flux vide (modèle qui « réfléchit » sans rien émettre, filtre…) : on retente sans flux
        response = client.models.generate_content(model=model, contents=contents, config=config)
        if response.text:
            yield response.text
        else:
            reason = response.candidates[0].finish_reason if response.candidates else "inconnue"
            raise RuntimeError(f"réponse vide du modèle {model} (raison : {reason})")


def diagnose() -> None:
    """python -m doctime.assistant : vérifie la clé, les modèles disponibles et une vraie réponse, en moins d'une minute."""
    if not api_key():
        print("GEMINI_API_KEY absente du fichier .env")
        return
    print(f"Modèles essayés dans l'ordre : {', '.join(candidates(_client())[:4])}")
    t0 = time.perf_counter()
    try:
        answer = "".join(ask("Réponds uniquement : OK", "Aucune donnée.", []))
    except Exception as exc:
        print(f"Pas de réponse : {exc}")
        print("Ce n'est pas bloquant pour le call : le reste du dashboard marche sans l'assistant.")
        return
    print(f"Réponse : {answer.strip()!r} en {time.perf_counter() - t0:.1f} s avec {_model_cache.get('model')}")


if __name__ == "__main__":
    diagnose()
