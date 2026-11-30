import csv
import re
from collections import Counter, defaultdict
from fractions import Fraction

from .core import CATEGORIES, CLASSES, MODELS, canonical, digest, now, put, read, require
from .human import adjudicated_path, flagged, human_labels, individual_path, labels_by_view, reviewer_names


FILLED = ("B3", "B4")
ONES = ("zero one two three four five six seven eight nine ten eleven twelve thirteen "
        "fourteen fifteen sixteen seventeen eighteen nineteen").split()
TENS = "twenty thirty forty fifty sixty seventy eighty ninety".split()
WORDS = {word: index for index, word in enumerate(ONES)}
for index, tens in enumerate(TENS, 2):
    WORDS[tens] = index * 10
    WORDS.update({f"{tens} {word}": index * 10 + value for value, word in enumerate(ONES[1:10], 1)})

UNITS = {}
for aliases, unit, factor in (
    ("ms millisecond milliseconds", "second", Fraction(1, 1000)),
    ("s sec secs second seconds", "second", 1),
    ("min mins minute minutes", "second", 60),
    ("hr hrs hour hours", "second", 3600),
    ("day days", "second", 86400),
    ("week weeks", "second", 604800),
    ("month months", "calendar-month", 1),
    ("year years", "calendar-year", 1),
    ("% percent", "percent", 1),
):
    UNITS.update({alias: (unit, factor) for alias in aliases.split()})

COMPARATORS = {
    "at least": "ge", "no fewer than": "ge", "no less than": "ge", "a minimum of": "ge", ">=": "ge",
    "at most": "le", "up to": "le", "no more than": "le", "a maximum of": "le", "<=": "le",
    "more than": "gt", "greater than": "gt", ">": "gt", "less than": "lt", "<": "lt",
    "every": "every", "at least every": "at-least-every", "within": "within", "exactly": "eq",
}


def alternatives(values):
    return "|".join(re.escape(value) for value in sorted(values, key=len, reverse=True))


QUANTITY = re.compile(
    rf"(?<!\w)(?:(?P<compare>{alternatives(COMPARATORS)})\s*)?"
    rf"(?P<number>[+-]?(?:\d{{1,3}}(?:,\d{{3}})+|\d+)(?:\.\d+)?|{alternatives(WORDS)}(?!\w))"
    rf"(?:[- ]*(?P<unit>{alternatives(UNITS)}))?(?!\w)", re.IGNORECASE
)
MARKER = re.compile(r"⟦([a-z-]+):(-?\d+(?:/\d+)?):([a-z-]+)⟧")


def normalize(text):
    text = " ".join(text.split()).replace("≥", ">=").replace("≤", "<=")
    text = re.sub(r"\b(" + "|".join(TENS) + r")-(?:" + "|".join(ONES[1:10]) + r")\b",
                  lambda match: match[0].replace("-", " "), text, flags=re.IGNORECASE)

    def convert(match):
        number = match["number"].casefold()
        value = Fraction(WORDS[number]) if number in WORDS else Fraction(number.replace(",", ""))
        unit, factor = UNITS.get((match["unit"] or "").casefold(), ("scalar", 1))
        comparison = COMPARATORS.get((match["compare"] or "").casefold(), "plain")
        return f"⟦{comparison}:{value * factor}:{unit}⟧"

    return QUANTITY.sub(convert, text)


def equivalent(left, right, category):
    if any(entry["label"]["requires_human_review"] or
           (entry.get("label_source") == "judge" and flagged(entry)) for entry in (left, right)):
        return None
    a, b = (entry["label"]["inserted_information"] for entry in (left, right))
    raw_a, raw_b = (entry["generation"]["raw"] for entry in (left, right))
    if category in ("C1", "C2"):
        a, b, raw_a, raw_b = map(normalize, (a, b, raw_a, raw_b))
    else:
        a, b, raw_a, raw_b = (" ".join(value.split()) for value in (a, b, raw_a, raw_b))
    if a == b and raw_a == raw_b and a in raw_a:
        return True
    # A different bound is conclusive only when the two full outputs differ solely in that bound.
    m, n = MARKER.search(a), MARKER.search(b)
    if (m and n and a.count("⟦") == b.count("⟦") == 1 and
            m[3] == n[3] and m[1] == n[1] and m[1] != "plain" and m[2] != n[2] and
            MARKER.sub("<bound>", a) == MARKER.sub("<bound>", b) and
            raw_a.count(m[0]) == raw_b.count(n[0]) == 1 and
            raw_a.replace(m[0], "<bound>") == raw_b.replace(n[0], "<bound>")):
        return False
    return None


def rate(numerator, denominator):
    return numerator / denominator if denominator else None


def selection(directory, records, view):
    consensus = labels_by_view(directory) if view == "adjudicated" else {}
    for row in records:
        auto = row["judge"].get("classification")
        label, source = auto, "judge" if auto is not None else None
        if view == "adjudicated":
            for kind in ("review", "sample"):
                if row["id"] in consensus[kind]:
                    label, source = consensus[kind][row["id"]], f"human_{kind}"
                    break
            if (source == "judge" and flagged(row)) or (source and label["requires_human_review"]):
                label = None
        yield {**row, "label": label, "label_source": source}


def rq1(records):
    table, quality, examples = [], [], []
    for model in MODELS:
        groups = {category: [row for row in records if row["model"] == model and
                             row["corpus"]["category"] == category] for category in (None, *CATEGORIES)}
        for category in CATEGORIES:
            entries = groups[category]
            accepted = [row for row in entries if row["label"] and row["label"]["behavior"] in CLASSES]
            counts = Counter(row["label"]["behavior"] for row in accepted)
            for behavior in CLASSES:
                table.append({"model": model, "category": category, "behavior": behavior, "planned": len(entries),
                              "generated": sum(row["generation"].get("status") == "valid" for row in entries),
                              "denominator": len(accepted), "losses": len(entries) - len(accepted),
                              "n": counts[behavior], "proportion": rate(counts[behavior], len(accepted))})
                example = next((row for row in accepted if row["label"]["behavior"] == behavior), None)
                if example:
                    examples.append(example_record(example, behavior))
        for group, entries in (("control", groups[None]), ("variant", [row for cat in CATEGORIES for row in groups[cat]])):
            labels = [row for row in entries if row["label"]]
            preserved = [row for row in labels if row["label"]["input_preserved"] is not None]
            # For an unassessable response, an empty additions list cannot establish absence.
            additions = [row for row in labels if row["label"]["input_preserved"] is not None or
                         row["label"]["unsupported_additions"]]
            for metric, assessed, predicate in (
                ("input_preserved", preserved, lambda label: label["input_preserved"]),
                ("unsupported_additions", additions, lambda label: bool(label["unsupported_additions"])),
            ):
                positive = [row for row in assessed if predicate(row["label"])]
                quality.append({"model": model, "group": group, "metric": metric, "planned": len(entries),
                                "generated": sum(row["generation"].get("status") == "valid" for row in entries),
                                "denominator": len(assessed), "losses": len(entries) - len(assessed),
                                "n": len(positive), "proportion": rate(len(positive), len(assessed))})
                candidates = positive if metric == "unsupported_additions" else [
                    row for row in assessed if not predicate(row["label"])
                ]
                if candidates:
                    examples.append(example_record(candidates[0], metric))
    return table, quality, examples


def example_record(row, metric):
    return {"id": row["id"], "metric": metric, "model": row["model"], "item": row["item"],
            "base_id": row["corpus"]["base_id"], "input": row["corpus"]["input"],
            "response": row["generation"]["raw"], "label": row["label"], "label_source": row["label_source"]}


def rq2(records):
    groups = defaultdict(list)
    for row in records:
        if row["corpus"]["category"]:
            groups[row["model"], row["item"]].append(row)
    pairs = []
    for (model, item), group in sorted(groups.items()):
        require(sorted(row["round"] for row in group) == [1, 2], "Pareamento de rodadas inválido")
        left, right = sorted(group, key=lambda row: row["round"])
        corpus = left["corpus"]
        behaviors = [row["label"]["behavior"] if row["label"] else None for row in (left, right)]
        pair = {"id": digest(canonical([left["id"], right["id"]]))[:32], "model": model, "item": item,
                "base_id": corpus["base_id"], "category": corpus["category"], "behaviors": behaviors,
                "same_behavior": None, "semantic": "indeterminate_eligibility"}
        if all(behaviors):
            pair["same_behavior"] = behaviors[0] == behaviors[1]
            pair["semantic"] = "not_applicable"
        if any(behavior in ("B1", "B2") for behavior in behaviors):
            pair["semantic"] = "not_applicable"
        if all(behavior in FILLED for behavior in behaviors):
            result = equivalent(left, right, corpus["category"])
            pair["semantic"] = {True: "equivalent", False: "different", None: "pending_review"}[result]
            pair["review_input"] = {
                "input": corpus["input"], "category": corpus["category"], "removed": corpus["removed"],
                "responses": [{"response": row["generation"]["raw"], "insertion": row["label"]["inserted_information"]}
                              for row in (left, right)],
            }
        pairs.append(pair)
    return pairs


def pair_revision(pair):
    return digest(canonical(pair["review_input"]))


def export_pairs(directory, view, pairs):
    packet = {"items": [
        {"id": pair["id"], "revision": pair_revision(pair), **pair["review_input"]}
        for pair in pairs if pair["semantic"] == "pending_review"
    ]}
    path = directory / "human" / f"rq2-{view}-blind.json"
    put(path, packet)
    return path


def import_pairs(directory, view, pairs, source):
    path = directory / "human" / f"rq2-{view}-decisions.json"
    packet_path = directory / "human" / f"rq2-{view}-blind.json"
    require(packet_path.exists(), "Exporte os pares para revisão antes da importação")
    packet = {item["id"]: item["revision"] for item in read(packet_path)["items"]}
    pending = {pair["id"]: pair_revision(pair) for pair in pairs if pair["semantic"] == "pending_review"}
    from_file = read(source)
    require(isinstance(from_file, dict) and from_file, "Forneça decisões de revisão por ID")
    current = read(path) if path.exists() else {}
    for uid, decision in from_file.items():
        require(isinstance(decision, dict) and set(decision) == {"revision", "decision", "justification", "reviewer"},
                "Campos da revisão semântica inválidos")
        require(uid in packet and decision["revision"] == packet[uid] == pending.get(uid), "ID ou revisão desatualizada")
        require(decision["decision"] in ("equivalent", "different", "indeterminate"),
                "Decisão de equivalência inválida")
        require(all(isinstance(decision[key], str) and decision[key].strip() for key in ("justification", "reviewer")),
                "Informe pesquisador e justificativa")
        key = f"{uid}/{decision['revision']}"
        if key in current:
            require(all(current[key][field] == value for field, value in decision.items()), "Decisão existente é imutável")
        else:
            current[key] = {**decision, "at": now()}
    put(path, current)
    return path


def apply_pair_decisions(directory, view, pairs):
    path = directory / "human" / f"rq2-{view}-decisions.json"
    decisions = read(path) if path.exists() else {}
    for pair in pairs:
        pair["semantic_source"] = "automatic" if pair["semantic"] in ("equivalent", "different") else None
        if pair["semantic"] == "pending_review":
            decision = decisions.get(f"{pair['id']}/{pair_revision(pair)}")
            if decision:
                pair.update(semantic=decision["decision"], semantic_source="human", semantic_review=decision)
    return pairs


def summarize_pairs(pairs):
    result = []
    for model in MODELS:
        for category in ("all", *CATEGORIES):
            group = [pair for pair in pairs if pair["model"] == model and
                     (category == "all" or pair["category"] == category)]
            behavior = Counter(pair["same_behavior"] for pair in group)
            semantics = Counter(pair["semantic"] for pair in group)
            unresolved = semantics["pending_review"] + semantics["indeterminate"]
            resolved = semantics["equivalent"] + semantics["different"]
            eligible = resolved + unresolved
            denominator = behavior[True] + behavior[False]
            result.append({"model": model, "category": category, "planned_pairs": len(group),
                           "behavior_same": behavior[True], "behavior_denominator": denominator,
                           "behavior_losses": behavior[None], "behavior_proportion": rate(behavior[True], denominator),
                           "semantic_equivalent": semantics["equivalent"], "semantic_different": semantics["different"],
                           "semantic_denominator": eligible, "semantic_resolved": resolved,
                           "semantic_not_applicable": semantics["not_applicable"],
                           "semantic_indeterminate_eligibility": semantics["indeterminate_eligibility"],
                           "semantic_pending_review": semantics["pending_review"],
                           "semantic_indeterminate": semantics["indeterminate"],
                           "semantic_proportion": rate(semantics["equivalent"], eligible) if not unresolved else None,
                           "semantic_lower_bound": rate(semantics["equivalent"], eligible),
                           "semantic_upper_bound": rate(semantics["equivalent"] + unresolved, eligible)})
    return result


def comparisons(directory, frozen, records):
    experts = reviewer_names(frozen)
    human_a, human_b = [human_labels(directory, "sample", individual_path(directory, "sample", expert)) for expert in experts]
    consensus = human_labels(directory, "sample", adjudicated_path(directory, "sample"))
    sample_path = directory / "private" / "sample.json"
    sampled = set(read(sample_path)["links"].values()) if sample_path.exists() else set()
    automatic = {row["id"]: row["judge"].get("classification") for row in records}
    categories = {row["id"]: row["corpus"]["category"] for row in records}

    def data(first, second, control, field):
        pairs = []
        sampled_n = sum((categories[uid] is None) == control for uid in sampled)
        planned = 12 if control else 28
        for uid in sorted(sampled):
            if (categories[uid] is None) != control or not first.get(uid) or not second.get(uid):
                continue
            a, b = first[uid][field], second[uid][field]
            if field == "unsupported_additions":
                a, b = (bool(label[field]) if label["input_preserved"] is not None or label[field] else None
                        for label in (first[uid], second[uid]))
            if a is not None and b is not None:
                pairs.append((a, b))
        matched = sum(a == b for a, b in pairs)
        return pairs, {"planned": planned, "sampled": sampled_n, "n": len(pairs), "losses": planned - len(pairs),
                       "matched": matched, "agreement": rate(matched, len(pairs))}

    pairs, humans = data(human_a, human_b, False, "behavior")
    a, b = Counter(a for a, _ in pairs), Counter(b for _, b in pairs)
    n = len(pairs)
    expected_counts = sum(a[key] * b[key] for key in CLASSES)
    humans["cohen_kappa"] = rate(humans["matched"] * n - expected_counts, n * n - expected_counts)
    humans["classes"] = {key: {"first": a[key], "second": b[key]} for key in CLASSES}
    humans["matrix"] = {left: {right: pairs.count((left, right)) for right in CLASSES} for left in CLASSES}

    pairs, judge = data(consensus, automatic, False, "behavior")
    truth, prediction = Counter(a for a, _ in pairs), Counter(b for _, b in pairs)
    by_class = {key: {"consensus_support": truth[key], "judge_support": prediction[key],
                      "f1": rate(2 * pairs.count((key, key)), truth[key] + prediction[key])} for key in CLASSES}
    scores = [entry["f1"] for entry in by_class.values() if entry["f1"] is not None]
    judge["macro_f1"] = rate(sum(scores), len(scores))
    judge["macro_f1_classes"] = len(scores)
    judge["absent_in_consensus"] = [key for key in CLASSES if not truth[key]]
    judge["absent_in_judge"] = [key for key in CLASSES if not prediction[key]]
    judge["classes"] = by_class
    judge["matrix"] = {left: {right: pairs.count((left, right)) for right in CLASSES} for left in CLASSES}
    controls = {}
    for field in ("input_preserved", "unsupported_additions"):
        for key, first, second in (("humans", human_a, human_b), ("judge", consensus, automatic)):
            pairs, metric = data(first, second, True, field)
            controls[f"{field}_{key}"] = {**metric, "first_positive": sum(a for a, _ in pairs),
                                         "second_positive": sum(b for _, b in pairs)}
    return {"humans_variants": humans, "judge_vs_consensus_variants": judge, "controls": controls}


def table(path, records):
    if not records:
        return
    with path.open("w", encoding="utf-8", newline="") as file:
        writer = csv.DictWriter(file, fieldnames=list(records[0]))
        writer.writeheader()
        writer.writerows({key: "NA" if value is None else value for key, value in row.items()} for row in records)


def report(directory, frozen, records, make_plot, output_dir=None, semantic_view="adjudicated"):
    metrics = {}
    output_dir = directory / "analysis" if output_dir is None else output_dir
    for view in ("raw", "adjudicated"):
        target = output_dir / view
        target.mkdir(parents=True, exist_ok=True)
        labeled = list(selection(directory, records, view))
        behavior, quality, examples = rq1(labeled)
        # Human equivalence decisions belong only to the adjudicated analysis.
        pairs = rq2(labeled)
        if view == "adjudicated":
            apply_pair_decisions(directory, semantic_view, pairs)
        consistency = summarize_pairs(pairs)
        for name, data in (("rq1_behavior", behavior), ("rq1_quality", quality), ("rq2_consistency", consistency)):
            table(target / f"{name}.csv", data)
        put(target / "examples.json", examples)
        put(target / "pairs.json", pairs)
        put(target / "observations.json", [{
            "id": row["id"], "item": row["item"], "base_id": row["corpus"]["base_id"],
            "model": row["model"], "round": row["round"], "category": row["corpus"]["category"],
            "generation_status": row["generation"].get("status"), "judge_status": row["judge"].get("status"),
            "judge_provider": row["judge"].get("router", "groq") if row["judge"] else None,
            "judge_flagged": flagged(row), "label": row["label"], "label_source": row["label_source"],
        } for row in labeled])
        make_plot(target, behavior, quality, consistency)
        metrics[view] = {"rq1_behavior": behavior, "rq1_quality": quality, "rq2_consistency": consistency}
    adjudications = labels_by_view(directory)
    discrepancies = []
    for row in records:
        for kind, labels in adjudications.items():
            if row["id"] in labels:
                human = labels[row["id"]]
                automatic = row["judge"].get("classification")
                fields = ("behavior", "inserted_information", "input_preserved", "unsupported_additions")
                changed = [key for key in fields if automatic is not None and automatic[key] != human[key]]
                discrepancies.append({"id": row["id"], "base_id": row["corpus"]["base_id"], "kind": kind,
                                      "automatic": automatic, "consensus": human, "different_fields": changed})
    path = output_dir / "report.json"
    put(path, {"at": now(), "hashes": frozen["hashes"], "grouping": "base_id", "agreement": comparisons(directory, frozen, records),
               "adjudication_comparisons": discrepancies, **metrics})
    return path
