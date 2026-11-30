"""Export the exact frozen labels and summary without exporting any free-form records."""
import csv

from reproduce_public import FIELDS, PUBLIC, ROOT, read_observations, summarize, write_figures
from src.core import canonical, digest, read

from article_data import ALL, CLEAN, GROQ, MATCHED, compute, load, measurements


def judgment(event):
    status = event.get("status", "missing")
    label = event.get("classification", {}) if status == "valid" else {}
    additions = label.get("unsupported_additions", [])
    preserved = label.get("input_preserved")
    return [
        status, label.get("behavior") or "", int(bool(event["requires_human_review"])) if event else "",
        int(preserved) if preserved is not None else "",
        int(bool(additions)) if preserved is not None or additions else "",
    ]


def main():
    directory, frozen, manifest, _, observations = load(ROOT)
    PUBLIC.mkdir(parents=True, exist_ok=True)
    path = PUBLIC / "observations.csv"
    with path.open("w", encoding="utf-8", newline="") as file:
        writer = csv.writer(file, lineterminator="\n")
        writer.writerow(FIELDS)
        for row in sorted(observations, key=lambda r: (r["item"], r["model"], r["round"])):
            writer.writerow([row["item"], row["corpus"]["base_id"], row["corpus"]["category"], row["model"],
                             row["round"], *judgment(row["judge"]), *judgment(row["groq"])])
    public = summarize(read_observations(path))
    internal = compute(observations)
    for key, scenario in (("cerebras_all", ALL), ("cerebras_unflagged", CLEAN), ("groq_complementary", GROQ),
                          ("cerebras_on_groq_subset", MATCHED)):
        for public_row, raw_row in zip(public[key]["behavior"], internal[scenario]["behavior"], strict=True):
            assert all(raw_row[k] == v for k, v in public_row.items())
        for public_row, raw_row in zip(public[key]["consistency"], internal[scenario]["consistency"], strict=True):
            assert all(raw_row[k] == v for k, v in public_row.items() if k != "semantic_eligible")
            assert raw_row["semantic_denominator"] == public_row["semantic_eligible"]
    for key, scenario in (("cerebras_all", ALL), ("cerebras_unflagged", CLEAN), ("groq_complementary", GROQ)):
        raw_quality = {(r["model"], r["group"], r["metric"]): r for r in internal[scenario]["quality"]}
        assert all(all(raw_quality[r["model"], r["group"], r["metric"]][k] == v for k, v in r.items())
                   for r in public[key]["quality"])
    recorded = read(directory / "cerebras/agreement.json")
    assert public["judge_agreement_all"] == {
        "n": recorded["n_comparable_variants"], "same": recorded["n_equal"], "agreement": recorded["agreement"],
        "kappa": recorded["cohen_kappa"], "matrix": recorded["confusion_matrix"],
    }
    summary = PUBLIC / "summary.json"
    summary.write_bytes(canonical(public) + b"\n")
    write_figures(PUBLIC / "figures", public)
    files = [path, summary, *sorted((PUBLIC / "figures").glob("*.svg"))]
    for figure in files[2:]:
        original = ROOT / "results/article/figures" / figure.name
        if original.exists():
            assert original.read_text(encoding="utf-8") == figure.read_text(encoding="utf-8")
    metadata = {
        "schema_version": 1, "generation_tasks": 132, "generation_seed": manifest["seed"],
        "human_sample_seed": manifest["sample_seed"], "human_response_validation": "pending",
        "source_dataset": {"name": "PURE", "doi": "10.5281/zenodo.7118517"},
        "frozen_reference_sha256": frozen["hashes"],
        "model_ids": {"gemini": frozen["config"]["models"]["gemini"]["id"], "qwen": frozen["config"]["models"]["qwen"]["id"],
                      "groq_judge": frozen["config"]["models"]["judge"]["id"], "cerebras_judge": "gpt-oss-120b"},
        "frozen_request_parameters": frozen["request_parameters"],
        "frozen_local_rate_limits": {role: setup["limits"] for role, setup in frozen["config"]["models"].items()},
        "frozen_max_attempts": frozen["config"]["max_attempts"],
        "cerebras_local_rate_limits": read(directory / "cerebras/amendment.json")["local_limits"],
        "execution_summary": measurements(ROOT, directory),
        "private_input_sha256": {p: digest((ROOT / p).read_bytes()) for p in (
            "results/official/generation.jsonl", "results/official/judge.jsonl",
            "results/official/cerebras/judgments.jsonl", "results/official/manifest.json",
            "results/official/private/mapping.json",
        )},
        "released_files_sha256": {p.relative_to(PUBLIC).as_posix(): digest(p.read_bytes()) for p in files},
    }
    (PUBLIC / "metadata.json").write_bytes(canonical(metadata) + b"\n")


if __name__ == "__main__":
    main()
