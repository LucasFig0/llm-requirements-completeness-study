"""Recompute the released descriptive statistics without the restricted source text."""
import argparse
import csv
import json
import re
import sys
from collections import Counter
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from src.core import CATEGORIES, CLASSES, MODELS, canonical, digest, read


PUBLIC = ROOT / "results/public"
FIELDS = ("item", "base", "category", "generator", "round",
          "cerebras_status", "cerebras_class", "cerebras_flagged", "cerebras_preserved", "cerebras_additions",
          "groq_status", "groq_class", "groq_flagged", "groq_preserved", "groq_additions")


def percentage(n, denominator):
    return n / denominator if denominator else None


def read_observations(path):
    with path.open(encoding="utf-8-sig", newline="") as handle:
        data = csv.DictReader(handle)
        if tuple(data.fieldnames or ()) != FIELDS:
            raise ValueError("Unexpected public observations schema")
        observations = list(data)
    for row in observations:
        if (not re.fullmatch(r"REQ-\d{2}(?:-C[1-4])?", row["item"]) or
                row["base"] != row["item"][:6] or
                row["category"] != (row["item"][7:] if len(row["item"]) > 6 else "") or
                row["generator"] not in MODELS or row["round"] not in ("1", "2")):
            raise ValueError("Invalid item or experimental stratum")
        for judge in ("cerebras", "groq"):
            status, cls = row[judge + "_status"], row[judge + "_class"]
            flags = [row[judge + "_" + field] for field in ("flagged", "preserved", "additions")]
            if (status not in ("valid", "review", "missing") or cls not in ("", *CLASSES) or
                    any(value not in ("", "0", "1") for value in flags) or
                    (status == "valid" and bool(cls) != bool(row["category"])) or
                    (status != "valid" and (cls or any(flags[1:])))):
                raise ValueError("Invalid automatic judgment")
    keys = {(row["item"], row["generator"], row["round"]) for row in observations}
    items = {row["item"]: row["category"] for row in observations}
    if (len(observations) != 132 or len(keys) != 132 or
            keys != {(item, model, number) for item in items for model in MODELS for number in ("1", "2")} or
            Counter(items.values()) != {"": 10, **CATEGORIES}):
        raise ValueError("Unexpected frozen study size")
    return observations


def filtered(row, judge, clean=False, matched=False):
    if row[judge + "_status"] != "valid" or (clean and row[judge + "_flagged"] != "0"):
        return None
    if matched and not row["groq_class"]:
        return None
    return row[judge + "_class"]


def analysis(observations, judge, clean=False, matched=False):
    distribution, quality, consistency = [], [], []
    transitions = Counter()
    for model in (*MODELS, "Ambos"):
        model_rows = [row for row in observations if row["generator"] == model or model == "Ambos"]
        for category in (*CATEGORIES, *(("Todas",) if model == "Ambos" else ())):
            target = [row for row in model_rows if row["category"] and
                      (row["category"] == category or category == "Todas")]
            labels = Counter(filtered(row, judge, clean, matched) for row in target)
            n = sum(labels[cls] for cls in CLASSES)
            for cls in CLASSES:
                distribution.append({"model": model, "category": category, "behavior": cls,
                                     "n": labels[cls], "denominator": n, "planned": len(target),
                                     "losses": len(target) - n, "proportion": percentage(labels[cls], n)})
        for group in ("control", "variant"):
            target = [row for row in model_rows if bool(row["category"]) == (group == "variant")]
            for field, metric in (("preserved", "input_preserved"), ("additions", "unsupported_additions")):
                values = [row[judge + "_" + field] for row in target if filtered(row, judge, clean, matched) is not None]
                denominator = values.count("0") + values.count("1")
                n = values.count("1")
                quality.append({"model": model, "group": group, "metric": metric, "denominator": denominator,
                                "planned": len(target), "n": n, "proportion": percentage(n, denominator)})
        if model == "Ambos":
            continue
        pairs = {}
        for row in model_rows:
            if row["category"]:
                pairs.setdefault((row["category"], row["item"]), {})[row["round"]] = filtered(row, judge, clean, matched)
        for category in ("all", *CATEGORIES):
            target = [(pair["1"], pair["2"]) for (c, _), pair in pairs.items() if category == "all" or category == c]
            classified = [(a, b) for a, b in target if a in CLASSES and b in CLASSES]
            same = sum(a == b for a, b in classified)
            if category == "all":
                transitions.update((model, a, b) for a, b in classified)
            both_filled = sum(a in ("B3", "B4") and b in ("B3", "B4") for a, b in target)
            ineligible = sum(a in ("B1", "B2") or b in ("B1", "B2") for a, b in target)
            consistency.append({
                "model": model, "category": category, "planned_pairs": len(target),
                "behavior_same": same, "behavior_denominator": len(classified),
                "behavior_losses": len(target) - len(classified),
                "behavior_proportion": percentage(same, len(classified)), "semantic_eligible": both_filled,
                "semantic_not_applicable": ineligible, "semantic_indeterminate_eligibility": len(target) - both_filled - ineligible,
            })
    return {"behavior": distribution, "quality": quality, "consistency": consistency, "transition": [
        {"model": model, "run_1": a, "run_2": b, "n": transitions[model, a, b]}
        for model in MODELS for a in CLASSES for b in CLASSES
    ]}


def agreement(observations, clean=False):
    pairs = Counter((row["groq_class"], row["cerebras_class"]) for row in observations
                    if filtered(row, "cerebras", clean) in CLASSES and filtered(row, "groq", clean) in CLASSES)
    n, same = sum(pairs.values()), sum(pairs[cls, cls] for cls in CLASSES)
    chance = sum(sum(pairs[cls, b] for b in CLASSES) * sum(pairs[a, cls] for a in CLASSES) for cls in CLASSES)
    return {"n": n, "same": same, "agreement": percentage(same, n),
            "kappa": percentage(same * n - chance, n * n - chance),
            "matrix": {a: {b: pairs[a, b] for b in CLASSES} for a in CLASSES}}


def summarize(observations):
    return {
        "derived_schema_version": 1, "human_validated_response_labels": 0,
        "semantic_note": "All six primary eligible pairs remain unresolved in the frozen analysis.",
        "cerebras_all": analysis(observations, "cerebras"),
        "cerebras_unflagged": analysis(observations, "cerebras", clean=True),
        "groq_complementary": analysis(observations, "groq"),
        "cerebras_on_groq_subset": analysis(observations, "cerebras", matched=True),
        "judge_agreement_all": agreement(observations),
        "judge_agreement_unflagged": agreement(observations, clean=True),
    }


def write_figures(output, result):
    from article_data import ALL, CLEAN
    from article_figures import render

    analyses = {ALL: result["cerebras_all"], CLEAN: result["cerebras_unflagged"]}
    for name, value in list(analyses.items()):
        analyses[name] = {**value, "transition": {(row["model"], row["run_1"], row["run_2"]): row["n"]
                                                   for row in value["transition"]}}
    matrix = {(a, b): n for a, row in result["judge_agreement_all"]["matrix"].items() for b, n in row.items()}
    output.mkdir(parents=True, exist_ok=True)
    render(output, analyses, matrix)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--output", type=Path, help="Optionally write summary.json and figures to a new output directory")
    args = parser.parse_args()
    metadata = read(PUBLIC / "metadata.json")
    for name, sha in metadata["released_files_sha256"].items():
        if digest((PUBLIC / name).read_bytes()) != sha:
            raise ValueError(f"Integrity check failed for {name}")
    result = summarize(read_observations(PUBLIC / "observations.csv"))
    if result != read(PUBLIC / "summary.json"):
        raise ValueError("Recomputed metrics differ from the public summary")
    if args.output:
        args.output.mkdir(parents=True, exist_ok=True)
        (args.output / "summary.json").write_bytes(canonical(result) + b"\n")
        write_figures(args.output / "figures", result)
        for published in (PUBLIC / "figures").glob("*.svg"):
            current = (args.output / "figures" / published.name).read_text(encoding="utf-8")
            if current != published.read_text(encoding="utf-8"):
                raise ValueError(f"Recomputed figure differs: {published.name}")
    print(json.dumps({"verified_observations": 132, "judge_agreement": result["judge_agreement_all"]}, indent=2))


if __name__ == "__main__":
    main()
