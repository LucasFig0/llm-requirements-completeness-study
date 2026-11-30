# Public release and reproducibility

## Materials and rights

| Material | Publication treatment |
| --- | --- |
| Project code, tests, original templates and method documentation | Release candidates. A repository-wide reuse licence has not been selected by the project owner. |
| Text-free observation data, numeric results and derived SVG figures | Included in the public release. The observation file exports recorded classes and boolean indicators. Judge justifications and content inserted into the gap remain in the local evidence. |
| PURE archive, source PDFs and the V7 excerpts and adaptations | Retained locally. Cite the source and obtain or verify corpus text permissions at the source-document level before redistributing extracts. |
| Raw model outputs, raw judgments and text-bearing article files | Retained locally for controlled review. The outputs can reproduce or closely restate source-document text. Keep associated provenance and check the account and model terms before releasing any output. |
| Evaluator worksheets, blind links, local approvals, diagnostics, full paths, account or request identifiers, credentials | Retained locally. The public observations have no labels from the human validation sample and include no private linking table. |
| Dependency installations, caches, model weights, tokenizer data and third-party standards | Installed or obtained upstream when needed. The project release contains package declarations and citations. |

The [PURE v2 record](https://zenodo.org/records/7118517) (DOI 10.5281/zenodo.7118517) lists [CC BY 4.0](https://creativecommons.org/licenses/by/4.0/). Its curators also document uncertainty about licensing and intellectual property for the documents collected from the web. The record-level licence does not settle every underlying document's rights. This release therefore uses source attribution and publishes numerical derivatives without verbatim source requirements. When redistribution is authorized, attribute the dataset and original documents where applicable, identify the CC licence and mark the study's deletions or other adaptations.

The [Gemini API terms](https://ai.google.dev/gemini-api/terms) describe use of generated content and potential attribution. The [Groq Services Agreement](https://console.groq.com/docs/legal/services-agreement) and [Cerebras terms](https://www.cerebras.ai/terms-of-service) refer to model-specific terms and applicable rights. Provider terms do not settle the underlying PURE document rights or the release of human-evaluation materials. The OpenRouter test produced an error and no experimental output. The project materials include citations to the ISO standard and approved papers rather than copies.

## Reproduction paths

The public calculation starts at [observations.csv](results/public/observations.csv). Each row represents one of the 132 official generations. The four model-and-round results for each item use the same base and category keys. `valid`, `review`, and `missing` identify schema-valid, review-only, and unavailable judgments. Empty fields indicate undefined values. `*_additions=1` means that the judge listed an external addition. This is an annotation and may include formatting or restatements. The public verifier reconstructs the same primary, unflagged, Groq complementary and matched-subset analyses.

An authorized full rebuild requires byte-identical `corpus_variantes_V7.md` and `data/corpus.jsonl`, plus the saved `results/official/` tree, the preparation evidence and `results/technical/`. Preserve the paths within this project when restoring the bundle. Restore the OpenRouter attempt and catalogue records from `results/preparation/` along with the Cerebras technical journal. Original checksums and the archived manifest allow the full build to verify prompts and join each observation to the original diaries. Run `python scripts/build_article.py` locally. The four article documents and detailed CSVs, many of which contain quoted data, are rebuilt under `results/article/`.

To rebuild the public export after full read-only verification, run `python scripts/export_public.py`. It checks the exported metrics against analysis of the original evidence. The public metadata records SHA-256 checksums of the released files and relative names and hashes of key private sources. Any historical absolute path in a preserved diagnostic stays in the original evidence. The full rebuild resolves those references relative to the receiving workspace.

### Independently authorized live replication

Use a fresh copy with authorized corpus text, verified free availability, and the same two generator IDs. Copy `data/configuration.example.json` to the ignored `data/local/configuration.json` and record the confirmed quotas there. Load credentials from the local environment. The approval file must document the human review and bind to the technical report. A separate run will produce new stochastic outputs.

```sh
python -m src validate
python -m src technical --config data/local/configuration.json
python -m src approval-template --config data/local/configuration.json
# Save the signed-off approval using that template under data/local/approval.json.
python -m src freeze --config data/local/configuration.json --approval data/local/approval.json --seed 42 --sample-seed 73
python -m src collect --confirm-collection
python -m src export-human --kind sample
python -m src judge
python -m src analyze
```

This sequence describes the original Groq protocol. The provider amendments in this study responded to observed service limits and are documented with the archived evidence. The **offline** instructions above reproduce the results of the completed study, including the Cerebras analysis.

## GitHub publication checklist

For the first release, create an empty GitHub repository named `llm-requirements-completeness-study`. Use this project directory as the root of a fresh local Git repository. The ancestor Git repository was consulted only for this project's path. Creating a project-root repository avoids staging material from unrelated directories.

```sh
git init -b main
git rev-parse --show-toplevel
git add -- .gitignore .gitattributes .env.example README.md PUBLICATION.md AGENTS.md METHODOLOGY.md PROMPTS.md requirements.txt data/configuration.example.json src tests scripts results/.gitkeep results/public
python scripts/audit_secrets.py --staged
git diff --cached --stat
git diff --cached --name-only
git commit -m "Release reproducible requirements completeness study artifact"
git remote add origin https://github.com/YOUR-OWNER/llm-requirements-completeness-study.git
git push -u origin main
```

Confirm that the repository root reported by Git is this project, that the staged audit passes, and that the staged list contains only the release materials. Review the author name and email before committing. GitHub offers a private commit email if desired. The commands use an explicit staging list and the audit checks the exact staged blobs. Values of credentials are suppressed. The scanner detects configured secrets and several standard formats. It cannot prove that arbitrary secrets or historical data outside the audited path are absent.

For a local audit after initialization, run `python scripts/audit_secrets.py`. To inspect reachable history and the index, run `python scripts/audit_secrets.py --only-history --git-dir .git`. See [GitHub's guide to importing local code](https://docs.github.com/en/migrations/importing-source-code/using-the-command-line-to-import-source-code/adding-locally-hosted-code-to-github).
