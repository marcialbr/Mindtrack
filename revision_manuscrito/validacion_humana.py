# -*- coding: utf-8 -*-
"""
Human validation of the LLM content labels, EJIHPE ejihpe-4666531 (revision R1).

Editor priority 1 / Reviewer 1: the human validation must be completed; model-model
agreement is not accepted.

Two clinically trained coders (both co-investigators) independently coded all 212
posts of the blind annotation corpus:
    humano_A.csv  Leivy P. Gonzalez-Ramirez
    humano_B.csv  Melina Miaja-Avila
No reconciliation / adjudication pass was carried out, so there is no single human
gold standard. Every model comparison is therefore reported against four reference
definitions that bracket the possible gold standard:
    A        coder A alone
    B        coder B alone
    union    either coder marked 1   (most sensitive reference)
    strict   both coders marked 1    (most specific reference)

Statistics, chosen for low base rates:
    po      raw (observed) proportion agreement
    kappa   Cohen's kappa with SE and Wald 95% CI
    pabak   prevalence-and-bias-adjusted kappa = 2*po - 1
    ac1     Gwet's AC1 with 95% CI (chance correction that does not collapse at
            extreme prevalence)
    psa     positive specific agreement = 2a / (2a + b + c), with Wilson-type
            bootstrap CI; this is the statistic that actually answers "do the two
            raters find the same positives", and it is reported as primary
    nsa     negative specific agreement
    pi      prevalence index |p(a) - p(d)|; bi bias index |p(b) - p(c)|
    mcnemar exact two-sided binomial test on the discordant cells (systematic bias)

Pure Python; no numpy/scipy (the project venv has neither).
"""
import csv, json, math, os, random, statistics as st, sys
from collections import defaultdict

HERE = os.path.dirname(os.path.abspath(__file__))
# the two coder files: $HUMANO_DIR, else data/ beside this script, else ../coder_files
DATA = next((d for d in (os.environ.get("HUMANO_DIR"), os.path.join(HERE, "data"),
                         os.path.join(os.path.dirname(HERE), "coder_files"))
             if d and os.path.exists(os.path.join(d, "humano_A.csv"))),
            os.path.join(HERE, "data"))
# the corpus, the key and the model labels: $MINDTRACK (a Mindtrack repo root), else the staged copy
UP = os.environ.get("MINDTRACK") or "/mnt/user-data/uploads/Mindtrack"
OUT = os.path.join(HERE, "out")

sys.path.insert(0, os.path.join(UP, "ig", "analisis", "estilo"))
from estadistica import signo_p, wilcoxon_p, bh_fdr  # noqa: E402

CODIGOS = ["expresion_simbolica", "desesperanza", "carga_percibida", "pertenencia",
           "dolor_psiquico", "atrapamiento", "busqueda_de_apoyo", "despedida"]
NO_SIMB = CODIGOS[1:]                     # the 7 distress categories
EN = {"expresion_simbolica": "Symbolic expression", "desesperanza": "Hopelessness",
      "carga_percibida": "Perceived burdensomeness", "pertenencia": "Thwarted belongingness",
      "dolor_psiquico": "Psychological pain", "atrapamiento": "Entrapment",
      "busqueda_de_apoyo": "Help-seeking", "despedida": "Farewell / leave-taking"}
random.seed(20261127)


# ---------------------------------------------------------------- input

def leer(ruta, clave="codigo"):
    if not os.path.exists(ruta):
        return None
    out = {}
    for r in csv.DictReader(open(ruta, encoding="utf-8-sig")):
        k = (r.get(clave) or r.get("﻿" + clave) or "").strip()
        if k:
            out[k] = r
    return out


def bit(v):
    v = str(v if v is not None else "").strip().lower()
    if v in ("1", "si", "sí", "true", "x"):
        return 1
    if v in ("0", "no", "false"):
        return 0
    return None


# ---------------------------------------------------------------- statistics

def tabla(a, b):
    """2x2 counts over complete pairs: a=both 1, b=x1y0, c=x0y1, d=both 0."""
    pares = [(x, y) for x, y in zip(a, b) if x is not None and y is not None]
    n11 = sum(1 for x, y in pares if x and y)
    n10 = sum(1 for x, y in pares if x and not y)
    n01 = sum(1 for x, y in pares if not x and y)
    n00 = sum(1 for x, y in pares if not x and not y)
    return n11, n10, n01, n00, len(pares)


def kappa_ci(n11, n10, n01, n00, n):
    """Cohen's kappa with the Fleiss-Cohen-Everitt asymptotic SE."""
    if not n:
        return float("nan"), float("nan"), float("nan"), float("nan")
    po = (n11 + n00) / n
    p1_ = (n11 + n10) / n          # rater 1 marginal positive
    p_1 = (n11 + n01) / n          # rater 2 marginal positive
    pe = p1_ * p_1 + (1 - p1_) * (1 - p_1)
    if pe >= 1:
        return float("nan"), float("nan"), float("nan"), po
    k = (po - pe) / (1 - pe)
    # asymptotic variance (Fleiss, Cohen & Everitt 1969)
    pij = [[n11 / n, n10 / n], [n01 / n, n00 / n]]
    pi_ = [p1_, 1 - p1_]
    p_j = [p_1, 1 - p_1]
    t1 = sum(pij[i][i] * ((1 - pe) - (pi_[i] + p_j[i]) * (1 - po)) ** 2 for i in range(2))
    t2 = (1 - po) ** 2 * sum(pij[i][j] * (p_j[i] + pi_[j]) ** 2
                             for i in range(2) for j in range(2) if i != j)
    t3 = (po * pe - 2 * pe + po) ** 2
    var = (t1 + t2 - t3) / (n * (1 - pe) ** 4)
    se = math.sqrt(var) if var > 0 else float("nan")
    return k, se, 1.96 * se if se == se else float("nan"), po


def ac1(n11, n10, n01, n00, n):
    """Gwet's AC1 with its variance-based 95% CI."""
    if not n:
        return float("nan"), float("nan")
    po = (n11 + n00) / n
    pi = ((n11 + n10) / n + (n11 + n01) / n) / 2.0      # mean positive prevalence
    pe = 2 * pi * (1 - pi)
    if pe >= 1:
        return float("nan"), float("nan")
    g = (po - pe) / (1 - pe)
    # Gwet (2008) variance
    cells = [(1, 1, n11), (1, 0, n10), (0, 1, n01), (0, 0, n00)]
    tot = 0.0
    for x, y, cnt in cells:
        if not cnt:
            continue
        pa_i = 1.0 if x == y else 0.0
        pe_i = ((x + y) / 2.0) * (1 - pi) + (1 - (x + y) / 2.0) * pi
        g_i = (pa_i - pe) / (1 - pe) - 2 * (1 - g) * (pe_i - pe) / (1 - pe)
        tot += cnt * (g_i - g) ** 2
    var = tot / (n * (n - 1)) if n > 1 else float("nan")
    se = math.sqrt(var) if var == var and var > 0 else float("nan")
    return g, 1.96 * se if se == se else float("nan")


def especificos(n11, n10, n01, n00):
    """Positive and negative specific agreement (Cicchetti & Feinstein 1990)."""
    psa = 2 * n11 / (2 * n11 + n10 + n01) if (2 * n11 + n10 + n01) else float("nan")
    nsa = 2 * n00 / (2 * n00 + n10 + n01) if (2 * n00 + n10 + n01) else float("nan")
    return psa, nsa


def boot_psa(a, b, B=4000):
    """Percentile bootstrap CI for positive specific agreement."""
    pares = [(x, y) for x, y in zip(a, b) if x is not None and y is not None]
    if not pares:
        return float("nan"), float("nan")
    n = len(pares)
    vals = []
    for _ in range(B):
        s = [pares[random.randrange(n)] for _ in range(n)]
        n11 = sum(1 for x, y in s if x and y)
        n10 = sum(1 for x, y in s if x and not y)
        n01 = sum(1 for x, y in s if not x and y)
        den = 2 * n11 + n10 + n01
        if den:
            vals.append(2 * n11 / den)
    if len(vals) < 100:
        return float("nan"), float("nan")
    vals.sort()
    return vals[int(.025 * len(vals))], vals[min(len(vals) - 1, int(.975 * len(vals)))]


def mcnemar_exacto(n10, n01):
    m = n10 + n01
    if m == 0:
        return float("nan")
    k = min(n10, n01)
    p = sum(math.comb(m, i) for i in range(k + 1)) / 2.0 ** m
    return min(1.0, 2 * p)


def par(a, b, etiqueta=""):
    n11, n10, n01, n00, n = tabla(a, b)
    k, se, ci, po = kappa_ci(n11, n10, n01, n00, n)
    g, gci = ac1(n11, n10, n01, n00, n)
    psa, nsa = especificos(n11, n10, n01, n00)
    lo, hi = boot_psa(a, b)
    p1_ = (n11 + n10) / n if n else float("nan")
    p_1 = (n11 + n01) / n if n else float("nan")
    return {
        "label": etiqueta, "n": n, "missing": len(a) - n,
        "pos_1": n11 + n10, "pos_2": n11 + n01,
        "n11": n11, "n10": n10, "n01": n01, "n00": n00,
        "po": po, "kappa": k, "kappa_se": se, "kappa_lo": k - ci if k == k and ci == ci else float("nan"),
        "kappa_hi": k + ci if k == k and ci == ci else float("nan"),
        "pabak": 2 * po - 1 if po == po else float("nan"),
        "ac1": g, "ac1_lo": g - gci if g == g and gci == gci else float("nan"),
        "ac1_hi": g + gci if g == g and gci == gci else float("nan"),
        "psa": psa, "psa_lo": lo, "psa_hi": hi, "nsa": nsa,
        "prevalence_index": abs(n11 / n - n00 / n) if n else float("nan"),
        "bias_index": abs(n10 / n - n01 / n) if n else float("nan"),
        "p_mcnemar": mcnemar_exacto(n10, n01),
        "prev_1": p1_, "prev_2": p_1,
    }


def diagnostico(pred, ref):
    pares = [(p, r) for p, r in zip(pred, ref) if p is not None and r is not None]
    tp = sum(1 for p, r in pares if p and r)
    fn = sum(1 for p, r in pares if (not p) and r)
    fp = sum(1 for p, r in pares if p and (not r))
    tn = sum(1 for p, r in pares if (not p) and (not r))
    f = lambda x, y: x / (x + y) if (x + y) else float("nan")
    sens, spec, ppv, npv = f(tp, fn), f(tn, fp), f(tp, fp), f(tn, fn)
    f1 = 2 * tp / (2 * tp + fp + fn) if (2 * tp + fp + fn) else float("nan")
    return {"n": len(pares), "tp": tp, "fn": fn, "fp": fp, "tn": tn,
            "sensitivity": sens, "specificity": spec, "ppv": ppv, "npv": npv, "f1": f1}


# ---------------------------------------------------------------- load

A, B = leer(os.path.join(DATA, "humano_A.csv")), leer(os.path.join(DATA, "humano_B.csv"))
clave = leer(os.path.join(UP, "anotacion", "clave_anotacion.csv"))
corpus = leer(os.path.join(UP, "anotacion", "corpus_anotacion.csv"))
modelos = {}
for p in ("anthropic", "openai", "local"):
    m = leer(os.path.join(UP, "resultados_ig", "capa2", "etiquetas_%s.csv" % p))
    if m:
        modelos[p] = m
cons3 = leer(os.path.join(UP, "resultados_ig", "capa2", "etiquetas_consenso3.csv"))
if cons3:
    modelos["consensus3"] = cons3

posts = sorted(set(A) & set(B))
assert len(posts) == 212, len(posts)
os.makedirs(OUT, exist_ok=True)
rep = {"n_posts": len(posts), "coders": {"A": "Leivy P. Gonzalez-Ramirez", "B": "Melina Miaja-Avila"},
       "models": list(modelos)}

va = {c: [bit(A[k].get(c)) for k in posts] for c in CODIGOS}
vb = {c: [bit(B[k].get(c)) for k in posts] for c in CODIGOS}

# ---------------------------------------------------------------- 1. A vs B

hh = []
for c in CODIGOS:
    hh.append(dict(category=c, category_en=EN[c], **par(va[c], vb[c], "A vs B")))
# composite: any of the 7 distress categories
anyA = [None if any(va[c][i] is None for c in NO_SIMB) else int(any(va[c][i] for c in NO_SIMB))
        for i in range(len(posts))]
anyB = [None if any(vb[c][i] is None for c in NO_SIMB) else int(any(vb[c][i] for c in NO_SIMB))
        for i in range(len(posts))]
hh.append(dict(category="any_of_7_distress", category_en="Any of the 7 distress categories",
               **par(anyA, anyB, "A vs B")))
rep["human_human"] = hh

# ---------------------------------------------------------------- 2. reference standards

def refs(c):
    a, b = va[c], vb[c]
    out = {"A": a, "B": b}
    out["union"] = [None if (x is None and y is None) else int(bool(x) or bool(y)) for x, y in zip(a, b)]
    out["strict"] = [None if (x is None or y is None) else int(bool(x) and bool(y)) for x, y in zip(a, b)]
    out["concordant"] = [x if (x is not None and x == y) else None for x, y in zip(a, b)]
    return out


rep["reference_sizes"] = {}
for c in CODIGOS:
    r = refs(c)
    rep["reference_sizes"][c] = {k: {"n": sum(1 for v in r[k] if v is not None),
                                     "positives": sum(1 for v in r[k] if v == 1)} for k in r}

# ---------------------------------------------------------------- 3. models vs humans

mv = []
for p, m in modelos.items():
    for c in CODIGOS:
        pred = [bit(m.get(k, {}).get(c)) for k in posts]
        for rname, rv in refs(c).items():
            d = diagnostico(pred, rv)
            ag = par(pred, rv, "%s vs %s" % (p, rname))
            mv.append(dict(model=p, category=c, category_en=EN[c], reference=rname,
                           model_positives=sum(1 for x in pred if x == 1),
                           ref_positives=sum(1 for x in rv if x == 1), **d,
                           kappa=ag["kappa"], kappa_lo=ag["kappa_lo"], kappa_hi=ag["kappa_hi"],
                           pabak=ag["pabak"], ac1=ag["ac1"], psa=ag["psa"],
                           psa_lo=ag["psa_lo"], psa_hi=ag["psa_hi"], po=ag["po"]))
    # composite
    anyM = [None if any(bit(m.get(k, {}).get(c)) is None for c in NO_SIMB)
            else int(any(bit(m.get(k, {}).get(c)) for c in NO_SIMB)) for k in posts]
    comp = {"A": anyA, "B": anyB,
            "union": [None if (x is None and y is None) else int(bool(x) or bool(y))
                      for x, y in zip(anyA, anyB)],
            "strict": [None if (x is None or y is None) else int(bool(x) and bool(y))
                       for x, y in zip(anyA, anyB)],
            "concordant": [x if (x is not None and x == y) else None for x, y in zip(anyA, anyB)]}
    for rname, rv in comp.items():
        d = diagnostico(anyM, rv)
        ag = par(anyM, rv)
        mv.append(dict(model=p, category="any_of_7_distress",
                       category_en="Any of the 7 distress categories", reference=rname,
                       model_positives=sum(1 for x in anyM if x == 1),
                       ref_positives=sum(1 for x in rv if x == 1), **d,
                       kappa=ag["kappa"], kappa_lo=ag["kappa_lo"], kappa_hi=ag["kappa_hi"],
                       pabak=ag["pabak"], ac1=ag["ac1"], psa=ag["psa"],
                       psa_lo=ag["psa_lo"], psa_hi=ag["psa_hi"], po=ag["po"]))
rep["models_vs_human"] = mv

# ---------------------------------------------------------------- 4. human vs model, each pair

pairs = []
for c in CODIGOS + ["any_of_7_distress"]:
    if c == "any_of_7_distress":
        series = {"A": anyA, "B": anyB}
        for p, m in modelos.items():
            series[p] = [None if any(bit(m.get(k, {}).get(x)) is None for x in NO_SIMB)
                         else int(any(bit(m.get(k, {}).get(x)) for x in NO_SIMB)) for k in posts]
    else:
        series = {"A": va[c], "B": vb[c]}
        for p, m in modelos.items():
            series[p] = [bit(m.get(k, {}).get(c)) for k in posts]
    names = list(series)
    for i in range(len(names)):
        for j in range(i + 1, len(names)):
            x, y = names[i], names[j]
            pairs.append(dict(category=c, rater_1=x, rater_2=y,
                              **par(series[x], series[y], "%s vs %s" % (x, y))))
rep["all_pairs"] = pairs

# ---------------------------------------------------------------- 5. within-person contrast on human labels

def contraste(valor):
    por = defaultdict(lambda: {"peri": [], "base": []})
    for i, k in enumerate(posts):
        v = valor(i)
        if v is None or k not in clave:
            continue
        por[clave[k]["id_paciente"]][clave[k]["ventana"]].append(v)
    pares = [d for d in por.values() if d["peri"] and d["base"]]
    difs = [st.mean(d["peri"]) - st.mean(d["base"]) for d in pares]
    up, down = sum(1 for x in difs if x > 0), sum(1 for x in difs if x < 0)
    pk, pn = sum(sum(d["peri"]) for d in pares), sum(len(d["peri"]) for d in pares)
    bk, bn = sum(sum(d["base"]) for d in pares), sum(len(d["base"]) for d in pares)
    return {"n_patients": len(pares), "up": up, "down": down,
            "peri": "%d/%d" % (pk, pn), "baseline": "%d/%d" % (bk, bn),
            "p_sign": signo_p(up, down) if up + down else float("nan"),
            "p_wilcoxon": wilcoxon_p(difs)}


contrastes = {}
for src, getter in (("A", lambda c: (lambda i: va[c][i])),
                    ("B", lambda c: (lambda i: vb[c][i])),
                    ("union", lambda c: (lambda i: None if (va[c][i] is None and vb[c][i] is None)
                                         else int(bool(va[c][i]) or bool(vb[c][i])))),
                    ("strict", lambda c: (lambda i: None if (va[c][i] is None or vb[c][i] is None)
                                          else int(bool(va[c][i]) and bool(vb[c][i]))))):
    filas = [dict(category=c, **contraste(getter(c))) for c in CODIGOS]
    qs = bh_fdr([f["p_wilcoxon"] for f in filas])
    for f, q in zip(filas, qs):
        f["q_fdr"] = q
    if src == "A":
        anyf = contraste(lambda i: anyA[i])
    elif src == "B":
        anyf = contraste(lambda i: anyB[i])
    elif src == "union":
        anyf = contraste(lambda i: None if (anyA[i] is None and anyB[i] is None)
                         else int(bool(anyA[i]) or bool(anyB[i])))
    else:
        anyf = contraste(lambda i: None if (anyA[i] is None or anyB[i] is None)
                         else int(bool(anyA[i]) and bool(anyB[i])))
    anyf["q_fdr"] = float("nan")
    filas.append(dict(category="any_of_7_distress", **anyf))
    contrastes[src] = filas
rep["within_person_human"] = contrastes

# ---------------------------------------------------------------- 6. descriptives / sensitivity

rep["coder_confidence"] = {
    "A": dict(sorted(((v or "(blank)"), sum(1 for k in posts if (A[k].get("confianza_anotador") or "").strip() == v))
                     for v in set((A[k].get("confianza_anotador") or "").strip() for k in posts))),
    "B": dict(sorted(((v or "(blank)"), sum(1 for k in posts if (B[k].get("confianza_anotador") or "").strip() == v))
                     for v in set((B[k].get("confianza_anotador") or "").strip() for k in posts))),
}
rep["coder_notes"] = {"A": {k: A[k]["notas"].strip() for k in posts if (A[k].get("notas") or "").strip()},
                      "B": {k: B[k]["notas"].strip() for k in posts if (B[k].get("notas") or "").strip()}}
rep["blank_cells"] = {"A": {c: sum(1 for v in va[c] if v is None) for c in CODIGOS},
                      "B": {c: sum(1 for v in vb[c] if v is None) for c in CODIGOS}}

# sensitivity: drop the rows coder A flagged as unviewable video, and the rows she rated low confidence
no_ver = [k for k in posts if "no puedo ver" in (A[k].get("notas") or "").lower()]
baja = [k for k in posts if (A[k].get("confianza_anotador") or "").strip().lower() == "baja"]
rep["sensitivity_subsets"] = {"A_notes_cannot_see_video": no_ver, "A_low_confidence": baja}
sens_rows = []
for nombre, excl in (("all 212", set()), ("excluding A 'cannot see video'", set(no_ver)),
                     ("excluding A low confidence", set(baja)),
                     ("excluding both", set(no_ver) | set(baja))):
    idx = [i for i, k in enumerate(posts) if k not in excl]
    for c in CODIGOS:
        a = [va[c][i] for i in idx]
        b = [vb[c][i] for i in idx]
        r = par(a, b)
        sens_rows.append(dict(subset=nombre, n_posts=len(idx), category=c,
                              po=r["po"], kappa=r["kappa"], pabak=r["pabak"],
                              ac1=r["ac1"], psa=r["psa"], pos_A=r["pos_1"], pos_B=r["pos_2"]))
rep["sensitivity_agreement"] = sens_rows

# text length of the posts the two coders split on, for symbolic expression
simb_disc = [k for i, k in enumerate(posts)
             if va["expresion_simbolica"][i] is not None and vb["expresion_simbolica"][i] is not None
             and va["expresion_simbolica"][i] != vb["expresion_simbolica"][i]]
sin_texto = [k for k in simb_disc if corpus and (corpus.get(k, {}).get("tiene_texto") or "").strip().lower() != "si"]
rep["symbolic_disagreement"] = {"n": len(simb_disc), "n_without_text": len(sin_texto),
                                "direction_A1_B0": sum(1 for i, k in enumerate(posts)
                                                       if va["expresion_simbolica"][i] == 1
                                                       and vb["expresion_simbolica"][i] == 0),
                                "direction_A0_B1": sum(1 for i, k in enumerate(posts)
                                                       if va["expresion_simbolica"][i] == 0
                                                       and vb["expresion_simbolica"][i] == 1)}

json.dump(rep, open(os.path.join(OUT, "validacion_humana.json"), "w", encoding="utf-8"),
          indent=1, ensure_ascii=False, default=lambda x: None if x != x else x)

# ---------------------------------------------------------------- csv output

def esc(filas, nombre):
    with open(os.path.join(OUT, nombre), "w", encoding="utf-8-sig", newline="") as f:
        keys = list(filas[0].keys())
        w = csv.DictWriter(f, fieldnames=keys)
        w.writeheader()
        for r in filas:
            w.writerow({k: ("" if (isinstance(v, float) and v != v) else
                            (round(v, 4) if isinstance(v, float) else v)) for k, v in r.items()})


esc(hh, "acuerdo_humanos.csv")
esc(mv, "modelos_vs_humanos.csv")
esc(pairs, "todos_los_pares.csv")
esc(sens_rows, "sensibilidad_acuerdo.csv")
for src, filas in contrastes.items():
    esc(filas, "contraste_humano_%s.csv" % src)

# ---------------------------------------------------------------- console


def fmt(x, d=3):
    if x is None or (isinstance(x, float) and x != x):
        return "  -  "
    return ("%." + str(d) + "f") % x


print("=" * 100)
print("HUMAN-HUMAN AGREEMENT, %d posts, coder A = Leivy, coder B = Melina" % len(posts))
print("=" * 100)
print("%-28s %5s %5s %6s %7s %-16s %6s %6s %-16s %7s" %
      ("category", "posA", "posB", "po", "kappa", "kappa 95% CI", "PABAK", "AC1", "PSA 95% CI", "McNemar"))
for r in hh:
    print("%-28s %5d %5d %6s %7s [%5s,%5s] %6s %6s %5s [%4s,%4s] %7s" % (
        r["category"], r["pos_1"], r["pos_2"], fmt(r["po"]), fmt(r["kappa"]),
        fmt(r["kappa_lo"], 2), fmt(r["kappa_hi"], 2), fmt(r["pabak"]), fmt(r["ac1"]),
        fmt(r["psa"], 2), fmt(r["psa_lo"], 2), fmt(r["psa_hi"], 2), fmt(r["p_mcnemar"])))

print()
print("Discordant cells (n10 = A1/B0, n01 = A0/B1)")
for r in hh:
    print("  %-28s n11=%3d n10=%3d n01=%3d n00=%3d   missing=%d" %
          (r["category"], r["n11"], r["n10"], r["n01"], r["n00"], r["missing"]))

print()
print("=" * 100)
print("MODELS VS HUMAN REFERENCES (union = either coder, strict = both coders)")
print("=" * 100)
for c in CODIGOS + ["any_of_7_distress"]:
    print("\n-- %s" % c)
    print("   %-11s %-10s %4s %4s %4s %4s %6s %6s %6s %7s %6s %6s" %
          ("model", "reference", "tp", "fn", "fp", "tn", "sens", "spec", "ppv", "kappa", "AC1", "PSA"))
    for r in mv:
        if r["category"] != c:
            continue
        if r["reference"] == "concordant":
            continue
        print("   %-11s %-10s %4d %4d %4d %4d %6s %6s %6s %7s %6s %6s" % (
            r["model"], r["reference"], r["tp"], r["fn"], r["fp"], r["tn"],
            fmt(r["sensitivity"], 2), fmt(r["specificity"], 2), fmt(r["ppv"], 2),
            fmt(r["kappa"]), fmt(r["ac1"], 2), fmt(r["psa"], 2)))

print()
print("=" * 100)
print("WITHIN-PERSON CONTRAST ON HUMAN LABELS (peri vs baseline, 18 patients)")
print("=" * 100)
for src, filas in contrastes.items():
    print("\n-- reference: %s" % src)
    for r in filas:
        print("   %-28s n=%2d up=%2d down=%2d  peri %-8s base %-8s sign P=%s  wilcoxon P=%s  q=%s" % (
            r["category"], r["n_patients"], r["up"], r["down"], r["peri"], r["baseline"],
            fmt(r["p_sign"], 3), fmt(r["p_wilcoxon"], 3), fmt(r.get("q_fdr"), 3)))

print()
print("Blank cells: A %s" % rep["blank_cells"]["A"])
print("             B %s" % rep["blank_cells"]["B"])
print("Coder confidence: A %s" % rep["coder_confidence"]["A"])
print("                  B %s" % rep["coder_confidence"]["B"])
print("Symbolic-expression disagreement: %s" % rep["symbolic_disagreement"])
print("A flagged 'cannot see video' on %d posts: %s" % (len(no_ver), no_ver))
print("\n-> %s" % OUT)

# ---------------------------------------------------------------- 7. symbolic-expression breakdown
import re as _re
_emoji = _re.compile('[\U0001F000-\U0001FAFF☀-➿←-⇿⬀-⯿️❤♥]')
_latin = _re.compile('[A-Za-zÁÉÍÓÚáéíóúÑñÜü]')
_rows = []
for _i, _k in enumerate(posts):
    _t = (corpus.get(_k, {}).get("texto") or "")
    _rows.append(dict(a=va["expresion_simbolica"][_i], b=vb["expresion_simbolica"][_i],
                      has_text=(corpus.get(_k, {}).get("tiene_texto") or "").strip().lower() == "si",
                      words=len(_t.split()), emoji=bool(_emoji.search(_t)), latin=bool(_latin.search(_t))))
_SUB = [("All 212 posts", lambda c: True),
        ("Caption contains an emoji or symbol", lambda c: c["has_text"] and c["emoji"]),
        ("Caption contains no Latin letters", lambda c: c["has_text"] and not c["latin"]),
        ("Caption, but no emoji or symbol", lambda c: c["has_text"] and not c["emoji"]),
        ("Caption of 3 words or fewer", lambda c: c["has_text"] and c["words"] <= 3),
        ("Caption of more than 10 words", lambda c: c["has_text"] and c["words"] > 10),
        ("No caption at all (image or video only)", lambda c: not c["has_text"])]
_sb = {"_order": [n for n, _ in _SUB]}
for _n, _f in _SUB:
    _s = [c for c in _rows if _f(c)]
    _sb[_n] = {"n": len(_s), "a": sum(1 for c in _s if c["a"] == 1), "b": sum(1 for c in _s if c["b"] == 1)}
rep["symbolic_breakdown"] = _sb
json.dump(rep, open(os.path.join(OUT, "validacion_humana.json"), "w", encoding="utf-8"),
          indent=1, ensure_ascii=False, default=lambda x: None if x != x else x)
print("\nSYMBOLIC-EXPRESSION BREAKDOWN")
for _n in _sb["_order"]:
    _v = _sb[_n]
    print("  %-42s n=%3d  A=%3d (%4.0f%%)  B=%d" % (_n, _v["n"], _v["a"],
          100 * _v["a"] / _v["n"] if _v["n"] else 0, _v["b"]))
