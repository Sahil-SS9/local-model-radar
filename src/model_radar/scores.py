"""Benchmark scoreboard: family names, cross-checked per-purpose scores, comparisons and quant quality.

Rules (Sahil, 17/12/26): never trust one source; a verdict needs at least two independent sources; sources
that point opposite ways make a comparison "disputed"; models are judged per slot against what runs there.
"""
import re
from statistics import mean


def is_claim_source(source):
    """True for a claim source; claims are never independent leaderboard evidence (R1 G2)."""
    return str(source or "").startswith("claim:")


VARIANT_TOKENS = {"gguf", "exl2", "exl3", "awq", "gptq", "nvfp4", "mxfp4", "fp8", "fp4", "int4", "int8", "bf16", "f16",
                  "bnb", "4bit", "8bit", "instruct", "it", "chat", "uncensored", "abliterated", "obliterated", "heretic",
                  "gsq", "rco", "basalt", "maya", "strata", "qat", "mlx", "dwq", "ud", "imatrix", "hf"}
MODE_TOKENS = {"thinking"}  # effort labels such as (High)/(Max) sit in brackets and are dropped with them
HARDWARE_START = re.compile(r"^(one|single|dual|two|three|four|\d+x|dgx|rtx|\d+gb|nvidia|gpus?|5090|6000)$")
ENGINE_TOKENS = {"tensorfold", "ternsorfold", "sglang", "vllm", "dspark", "exl3", "exl2", "fp8", "nvfp4", "mtp", "gguf"}
QUANT_LABEL = re.compile(r"(?i)[-_.]?(?:UD-)?(?:I?Q\d(?:_K)?(?:_[A-Z0-9]+)*|BF16|F16|F32)(?=$|[-_.])")
BPW = re.compile(r"(?i)[-_]?\d+(?:\.\d+)?bpw")
SIZE_RE = re.compile(r"(?i)(?<![A-Za-z0-9.])(\d+(?:\.\d+)?)B(?![A-Za-z])")
# Parts of a model, never the model itself. Strong markers always count; weak ones only on derived uploads.
PART_STRONG = re.compile(r"(?i)(mmproj|vision[-_]?encoder|audio[-_]?encoder|text[-_]?encoder|encoder[-_]?only)")
PART_WEAK = re.compile(r"(?i)((?<![a-z])draft(?![a-z])|(?<![a-z])eagle\d*(?![a-z])|(?<![a-z0-9])\d+[-_]?layers?(?![a-z]))")
DERIVED = ("quantized", "finetune", "merge", "adapter")
LABEL_BITS = {"Q8_0": 8.5, "Q6_K": 6.6, "Q5_K_M": 5.7, "Q5_K_S": 5.5, "Q4_K_M": 4.8, "Q4_K_S": 4.6, "IQ4_XS": 4.3,
              "IQ4_NL": 4.5, "Q3_K_L": 4.3, "Q3_K_M": 3.9, "Q3_K_S": 3.5, "IQ3_M": 3.7, "IQ3_S": 3.4, "IQ3_XS": 3.3,
              "IQ3_XXS": 3.1, "Q2_K": 2.6, "IQ2_M": 2.7, "IQ2_S": 2.5, "IQ2_XS": 2.3, "IQ2_XXS": 2.1, "IQ1_M": 1.75,
              "IQ1_S": 1.56, "BF16": 16.0, "F16": 16.0, "F32": 32.0, "MXFP4": 4.25, "MXFP4_MOE": 4.25}


def _tokens(name):
    s = (name or "").strip().split("/")[-1]
    s = re.sub(r"\(.*?\)", " ", s).split(",")[0]
    s = BPW.sub("", s)
    s = QUANT_LABEL.sub("", s)
    s = s.lower().replace("_", "-").replace(" ", "-").replace(".", "-").replace("[", "-").replace("]", "-")
    return [t for t in re.split(r"-+", s) if t]


def family_key(name):
    toks = [t for t in _tokens(name) if t not in VARIANT_TOKENS and t not in MODE_TOKENS]
    return "-".join(toks) or None


def recipe_family(slug):
    toks = _tokens(slug)
    for i, t in enumerate(toks):
        if HARDWARE_START.match(t):
            toks = toks[:i]
            break
    while toks and toks[-1] in ENGINE_TOKENS:
        toks = toks[:-1]
    return family_key("-".join(toks))


def size_from_name(name):
    m = SIZE_RE.search(name or "")
    return float(m.group(1)) * 1e9 if m else None


def is_partial(item, base_params=None, variants=None):
    """True for an encoder, draft head, cut-down layer set or a file far too small to be the whole base model."""
    name = (item.get("id") or item.get("title") or "").split("/")[-1]
    if PART_STRONG.search(name):
        return True
    rel, bases = item.get("base_relation"), item.get("base_models") or []
    if rel not in DERIVED or not bases:
        return False
    if PART_WEAK.search(name):
        return True
    base = max([v for v in (base_params or {}).values() if v] or [0]) or size_from_name(bases[0].split("/")[-1])
    if not base:
        return False
    params = item.get("params")
    if rel in ("finetune", "merge") and params and params < 0.5 * base:
        return True  # quant repos report packed tensor counts, so only full-precision counts are compared
    vlist = variants.get("variants") if isinstance(variants, dict) else variants
    if rel == "quantized" and vlist and max(v["gb"] for v in vlist) * 8e9 / base < 1.0:
        return True  # under one bit per base parameter cannot be the whole model
    return False


def item_family(item, base_params=None, variants=None):
    """Quants and finetunes are judged as their base model until they publish their own scores; parts never are."""
    if item.get("base_relation") in DERIVED and item.get("base_models") and not is_partial(item, base_params, variants):
        return family_key(item["base_models"][0])
    return family_key(item.get("id") or item.get("title") or "")


def retention(bits, params):
    """Share of full-model quality a quant keeps. A starting prior until measured KLD/accuracy data is wired in:
    big models tolerate low bit widths far better than small ones."""
    p = params or 0
    if bits >= 6:
        return 1.0
    if bits >= 4.5:
        return 0.995
    if bits >= 3.5:
        return 0.985
    if bits >= 2.5:
        return 0.97 if p >= 100e9 else 0.95
    if bits >= 2.0:
        return 0.95 if p >= 200e9 else 0.90
    return 0.85


def bits_for(label, gb, params):
    if params:
        return gb * 1e9 * 8 / params
    key = (label or "").upper()
    key = key[3:] if key.startswith("UD-") else key
    return LABEL_BITS.get(key)


LINK_MIN_SHARED = 6  # models two leaderboards must share before one can be lined up with the other
LINK_MIN_R = 0.7  # and how closely they must agree on those models (Pearson r)
NON_REASONING = re.compile(r"(?i)\bnon[- ]?reasoning\b")
# When two leaderboards cover our models equally, anchor on the one whose method scores every purpose on the same
# 0-100 scale, so purposes stay comparable inside a slot score.
ANCHOR_PREFERENCE = {"benchlm": 3, "artificial-analysis": 2, "llm-stats": 1}
# The gap that counts as real, per purpose, in its own units: arena Elo (95% intervals are 10-15 points), word
# accuracy in per cent (0.5 points is about a tenth of the errors at 5% WER) and MTEB averages. Others use 3 points.
PURPOSE_MARGINS = {"image": 25.0, "image_edit": 25.0, "video_t2v": 25.0, "video_i2v": 25.0, "tts": 25.0,
                   "stt": 0.5, "embeddings": 1.0}
PURPOSE_UNITS = {"image": "Elo", "image_edit": "Elo", "video_t2v": "Elo", "video_i2v": "Elo", "tts": "Elo",
                 "stt": "word accuracy %", "embeddings": "MTEB average"}


def _label(name):
    return " ".join(re.findall(r"\((.*?)\)", name or ""))


def _fit(xs, ys):
    """Least-squares line ys ~ a + b*xs and the correlation r."""
    mx, my = mean(xs), mean(ys)
    sxx = sum((x - mx) ** 2 for x in xs)
    syy = sum((y - my) ** 2 for y in ys)
    if sxx <= 0 or syy <= 0:
        return None
    sxy = sum((x - mx) * (y - my) for x, y in zip(xs, ys))
    b = sxy / sxx
    return my - b * mx, b, sxy / (sxx * syy) ** 0.5


class Scoreboard:
    """Cross-checked per-purpose scores, judged on one scale (Sahil 18/12: "the scoring doesnt look correct").

    - Values stay on their own 0-100 scale: a short list can never turn a model into a perfect 100.
    - Per purpose, one leaderboard is the anchor (the one covering most of the models we care about). Another
      leaderboard is lined up with it by a straight-line fit over the models both score, but only when they share
      enough models and agree on them; otherwise it stays out of the averaged score.
    - Comparisons are like-for-like: only tests both models took, converted to the anchor's scale when lined up.
    - A "non-reasoning" result is not mixed with reasoning results of the same model.
    - Lower-is-better lists (word error rate) are read as accuracy (100 minus the error rate in per cent).
    """

    def __init__(self, records, min_sources=2, dispute_points=10.0, focus=None, margins=None):
        self.records = list(records)
        self.min_sources = min_sources
        self.dispute = dispute_points
        self.margins = dict(PURPOSE_MARGINS, **(margins or {}))
        rows, lower = {}, {}
        for r in self.records:
            if r.get("value") is None:
                continue
            if r.get("claim") or is_claim_source(r.get("source")):
                continue  # R1 G2: claims never enter the independent scoreboard
            fam = family_key(r.get("name"))
            if not fam:
                continue
            key = (r["purpose"], r["source"], r.get("sub") or "")
            lower[key] = bool(r.get("lower_better"))
            rows.setdefault(key, {}).setdefault(fam, []).append((float(r["value"]), _label(r.get("name"))))
        reasoned = {(p, fam) for (p, _, _), fams in rows.items() for fam, vals in fams.items()
                    if any(not NON_REASONING.search(lab) for _, lab in vals)}
        self.lists, self.native, self.notes = {}, {}, {}
        for key, fams in sorted(rows.items()):
            p, src, sub = key
            pick = min if lower[key] else max
            chosen = {}
            for fam, vals in fams.items():
                pool = [(v, lab) for v, lab in vals if not NON_REASONING.search(lab)]
                if not pool:
                    self.notes[(p, fam, src, sub)] = "non-reasoning"
                    if (p, fam) in reasoned:
                        self.native.setdefault(key, {})[fam] = pick(v for v, _ in vals)
                        continue  # kept as evidence, never averaged against reasoning results
                    pool = vals
                chosen[fam] = pick(v for v, _ in pool)
            self.native.setdefault(key, {}).update(chosen)
            if not chosen:
                continue
            if lower[key]:  # error rates read as accuracy: a WER of 4.25% is 95.75% of words right
                frac = all(0 <= v <= 1.0 for v in chosen.values())
                scaled = {f: 100.0 * (1 - v) if frac else 100.0 - v for f, v in chosen.items()}
            else:
                frac = all(0 <= v <= 1.0 for v in chosen.values())
                scaled = {f: v * 100.0 if frac else v for f, v in chosen.items()}
            if scaled:
                self.lists.setdefault(p, {})[(src, sub)] = scaled
        focus = set(focus or [])
        self.anchor, self.links, self.table = {}, {}, {}
        for p, lists in self.lists.items():
            best = None
            for anchor in lists:  # the anchor whose lined-up group covers most of our models wins
                links = self._links(lists, anchor)
                covered = set().union(*(set(lists[k]) for k, v in links.items() if v is not None)) & focus
                rank = (len(covered), ANCHOR_PREFERENCE.get(anchor[0], 0), len(lists[anchor]), anchor)
                if best is None or rank > best[0]:
                    best = (rank, anchor, links)
            _, anchor, links = best
            self.anchor[p] = anchor
            self.links[p] = links
            per = {}
            for k, fams in lists.items():
                if links[k] is None:
                    continue
                a, b = links[k]
                for fam, v in fams.items():
                    per.setdefault(fam, {}).setdefault(k[0], []).append(a + b * v)
            self.table[p] = {fam: {s: mean(vs) for s, vs in d.items()} for fam, d in per.items()}
        self.families = {fam for lists in self.lists.values() for fams in lists.values() for fam in fams}

    @staticmethod
    def _links(lists, anchor):
        """Line each list up with the anchor, directly or through a list already lined up (fits compose)."""
        links = {anchor: (0.0, 1.0)}
        changed = True
        while changed:
            changed = False
            for k in sorted(lists):
                if k in links:
                    continue
                for j in sorted(links):
                    shared = sorted(set(lists[k]) & set(lists[j]))
                    if len(shared) < LINK_MIN_SHARED:
                        continue
                    fit = _fit([lists[k][f] for f in shared], [lists[j][f] for f in shared])
                    if fit and fit[1] > 0 and fit[2] >= LINK_MIN_R:
                        aj, bj = links[j]
                        links[k] = (aj + bj * fit[0], bj * fit[1])
                        changed = True
                        break
        for k in lists:
            links.setdefault(k, None)
        return links

    def match(self, family):
        if not family:
            return None
        if family in self.families:
            return family
        toks = family.split("-")
        while len(toks) > 1 and re.fullmatch(r"\d{3,4}", toks[-1]):
            toks = toks[:-1]
            if "-".join(toks) in self.families:
                return "-".join(toks)
        pref = [f for f in self.families if f.startswith(family + "-")]
        return pref[0] if len(pref) == 1 else None

    def score(self, family, purpose):
        per = self.table.get(purpose, {}).get(family) or {}
        if not per:
            return None
        return {"value": mean(per.values()), "sources": dict(per), "n": len(per)}

    def evidence(self, family):
        """Every result behind a model, including tests that could not be lined up and set-aside rows."""
        out = []
        for (p, src, sub), fams in sorted(self.native.items()):
            if family not in fams:
                continue
            link = self.links.get(p, {}).get((src, sub))
            out.append({"purpose": p, "source": src, "sub": sub, "value": fams[family],
                        "scaled": (self.lists.get(p, {}).get((src, sub)) or {}).get(family),
                        "lined_up": link is not None and family in (self.lists.get(p, {}).get((src, sub)) or {}),
                        "anchor": self.anchor.get(p) == (src, sub), "note": self.notes.get((p, family, src, sub))})
        return out

    def slot_detail(self, family, weights):
        parts = [(p, w, self.score(family, p)) for p, w in (weights or {}).items()]
        have = [(p, w, s) for p, w, s in parts if s]
        total = sum(w for _, w, _ in parts) or 1.0
        missing = [p for p, _, s in parts if not s]
        if not have:
            return {"value": None, "coverage": 0.0, "missing": missing, "purposes": {}, "min_sources": 0}
        got = sum(w for _, w, _ in have)
        return {"value": sum(w * s["value"] for _, w, s in have) / got, "coverage": got / total, "missing": missing,
                "purposes": {p: round(s["value"], 1) for p, _, s in have}, "min_sources": min(s["n"] for _, _, s in have)}

    def unit_margin(self, purpose, margin=3.0):
        """The gap that counts as a real difference, in the purpose's own units (Elo, word accuracy, 0-100)."""
        return self.margins.get(purpose, margin)

    def compare(self, cand, inc, weights, margin=3.0, one_source_gap=None):
        """Like-for-like gap between two models. Each purpose's gap is measured in its own margins, so a 25-point
        Elo gap and a 3-point benchmark gap weigh the same; "diff" is reported in the purposes' own units.
        R1 G2: a confirmed win needs two independent supporting sources; one independent source ahead is
        provisional and needs >=50% coverage of the slot's positive weights and positive deltas on every compared
        purpose. Coverage and missing purposes are always reported."""
        positive = {p: w for p, w in (weights or {}).items() if w > 0}
        total_w = sum(positive.values()) or 1.0
        per_purpose, used, compared, disputed = [], set(), set(), False
        pub_rows = {}  # publisher -> [(weight, diff, margin)] over its comparable purposes
        for purpose, w in positive.items():
            by_source = {}
            for k, fams in self.lists.get(purpose, {}).items():
                if is_claim_source(k[0]):
                    continue
                if cand in fams and inc in fams:
                    link = self.links[purpose].get(k)
                    by_source.setdefault(k[0], []).append((link[1] if link else 1.0) * (fams[cand] - fams[inc]))
            if not by_source:
                continue
            diffs = {src: mean(v) for src, v in by_source.items()}
            used |= set(diffs)
            compared.add(purpose)
            m = self.unit_margin(purpose, margin)
            for src, d in diffs.items():
                pub_rows.setdefault(src, []).append((w, d, m))
            vals = list(diffs.values())
            if max(vals) > self.dispute * m / margin and min(vals) < -self.dispute * m / margin:
                disputed = True
            per_purpose.append((w, mean(vals), m))
        # R1 review fix 1: a publisher supports only when its own signed weighted result over its comparable
        # purposes is positive. An opposing or neutral publisher can never confirm a win.
        pub_step = {src: sum(w * d / m for w, d, m in rows) / sum(w for w, _, _ in rows)
                    for src, rows in pub_rows.items()}
        support = {src for src, st in pub_step.items() if st > 0}
        if not per_purpose:
            return {"verdict": "insufficient", "diff": None, "sources": 0, "coverage": 0.0,
                    "missing": sorted(positive), "support": 0}
        coverage = sum(w for w, _, _ in per_purpose) / total_w
        base = {"sources": len(used), "sources_list": sorted(used), "coverage": round(coverage, 2),
                "missing": sorted(set(positive) - compared), "support": len(support)}
        total = sum(w for w, _, _ in per_purpose)
        diff = sum(w * d for w, d, _ in per_purpose) / total
        steps = sum(w * d / m for w, d, m in per_purpose) / total  # the gap in margins
        base["diff"] = round(diff, 1)
        base["steps"] = round(steps, 2)  # signed gain in purpose-margin units (comparable across slots)
        if len(used) < self.min_sources:
            # one source far behind drops a slot; one source ahead is provisional (never confirmed)
            if one_source_gap is not None and steps <= -one_source_gap / margin and all(d <= 0 for _, d, _ in per_purpose):
                return dict(base, verdict="below-one-source")
            if len(used) == 1 and steps >= 1 and all(d > 0 for _, d, _ in per_purpose) and not disputed \
                    and coverage >= 0.5:
                return dict(base, verdict="beats-one-source")
            return dict(base, verdict="insufficient")
        if disputed:
            return dict(base, verdict="disputed")
        if steps >= 1 and len(support) >= self.min_sources:
            return dict(base, verdict="beats")
        if steps <= -1:
            return dict(base, verdict="below")
        return dict(base, verdict="par")
