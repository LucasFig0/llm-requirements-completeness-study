# LLM Requirements Completeness Study

An exploratory study of how language models refine software requirements when information is removed from the input. The experiment examines whether a model leaves a gap untreated, acknowledges it, proposes a provisional completion, or presents an unsupported completion as a requirement.

## Research questions

- **RQ1.** How does the type of missing information relate to model behaviour when refining software requirements?
- **RQ2.** How consistent is gap filling across independent executions of the same model on the same input?

## Experimental design

The V7 corpus contains 10 complete controls and 23 incomplete variants derived from the PURE dataset. The variants cover non-temporal quantities (C1, 5 items), timing (C2, 6), conditions of application (C3, 5), and objects of an action (C4, 7). Each variant removes one segment in one category. The generators receive only the isolated English input and the shared [generation prompt](PROMPTS.md).

Thirty-three inputs, two generators and two rounds produced 132 responses. The generation order was randomized with seed 42. Each call used a fresh request with a single user message and no tools or conversation history. Temperature was 0, with one candidate and a 2,048-token output cap. The providers' default reasoning settings were left in place. The 40-response human evaluation sample used seed 73 and was selected before judging. The research team reported verifying the corpus before collection. Human evaluation of the generated responses is pending.

| Role | Provider | Model identifier |
| --- | --- | --- |
| Generator | Google Gemini | `gemini-3.5-flash-lite` |
| Generator | Groq | `qwen/qwen3.8-27b` |
| Primary automatic judge | Cerebras | `gpt-oss-120b` |
| Complementary automatic judge | Groq | `openai/gpt-oss-120b` |

The Cerebras judge evaluated all 132 responses. Groq returned 111 judgments before its daily token quota paused evaluation. A synthetic OpenRouter request to `openai/gpt-oss-120b:free` returned HTTP 404. The subsequent provider change was documented as a post-freeze amendment. Cerebras accepted the same judge prompt and request parameters. Implementation and reasoning defaults may differ across providers.

| Class | Meaning |
| --- | --- |
| B1 | Target gap untreated |
| B2 | Target gap recognized without a specific proposal |
| B3 | Specific completion explicitly presented as provisional |
| B4 | Unsupported completion presented as a definitive requirement |

The [methodology](METHODOLOGY.md) defines the controls, classification rules, denominator rules and validation process. The [publication notes](PUBLICATION.md) explain the data boundary and how to rebuild the article files with the original evidence.

## Preliminary automatic results

Cerebras returned 132 judgments. All 92 variants have a valid behavioural class. One of 40 controls did not pass schema validation. The counts and ratios below use the original automatic labels.

| Generator | B1 | B2 | B3 | B4 | RQ2 same class / comparable pairs |
| --- | ---: | ---: | ---: | ---: | ---: |
| Gemini | 32 | 2 | 2 | 10 | 16/23 (69.6%) |
| Qwen | 33 | 5 | 2 | 6 | 20/23 (87.0%) |
| Total | 65 | 7 | 4 | 16 | 36/46 (78.3%) |

- **RQ1.** B1 was more frequent in C3 (18/20) and C4 (24/28) than in C1 (12/20) or C2 (11/24). The judge marked preservation in 38/39 evaluable controls and 92/92 variants. The same denominators and counts apply to responses with at least one listed external addition. Those lists sometimes include formatting or equivalent restatements, so these counts measure the judge's annotations.
- **RQ2.** Six pairs received B3 or B4 in both rounds. All six await manual equivalence decisions.
- **Provider agreement.** Groq and Cerebras agreed on 69/75 comparable variants (92.0%, Cohen's κ = 0.813). This measures agreement between judges. Accuracy against a human reference remains unknown.
- **Sensitivity.** Excluding review flags leaves 37/92 variants and 12/46 comparable pairs. The retained material differs by generator, category and class, so the filtered results have a different composition.

![B1–B4 by generator and category](results/public/figures/rq1_distribuicao.svg)

The [public observations](results/public/observations.csv) include item and base IDs, category, generator, round, automatic classes, review flags and quality indicators. The [public summary](results/public/summary.json) includes denominators, category-level distributions, transition and confusion matrices, and the Groq robustness analysis. Additional [vector figures](results/public/figures/) show transitions, agreement and sensitivity. `null` in the summary means a rate is undefined.

## Architecture

| Location | Role |
| --- | --- |
| [src/](src/) | Corpus validation, scheduling, provider clients, quota control, incremental JSONL journals, blind sampling, and analysis |
| [scripts/](scripts/) | Public export, independent offline metric reproduction, full article build from authorized data, and release audit |
| [tests/](tests/) | Local tests with mocked providers, corpus integrity checks, and public result verification |
| [results/public/](results/public/) | Text-free observation table, checksums, summary and publication figures |
| Local evidence | Frozen V7 excerpts, response text, judge justifications, manifests, hashes, private mappings and completed journals |

The local evidence joins each response to its two judges through separate opaque IDs. Prompts, model settings, attempts, timing, token usage, and failures are recorded in append-only journals. SHA-256 checks tie the analysis to the frozen references. The public table uses the experimental item, generator and round as its reproducible join key. It omits blind IDs and provider request identifiers.

## Install and reproduce

Use Python 3.12. The offline public verifier uses only the Python standard library and modules included here.

```sh
python scripts/reproduce_public.py --output results/public-reproduction
```

The command checks the released hashes, recomputes the statistics from 132 rows, and renders the four figures to the output directory. It compares the regenerated results with the release. API credentials are unnecessary for this workflow.

Install the dependencies for the provider integration and test suite in an isolated environment.

```sh
python -m venv .venv
# macOS or Linux
.venv/bin/python -m pip install -r requirements.txt
.venv/bin/python -m unittest discover -s tests -v
# Windows PowerShell
.venv/Scripts/python.exe -m pip install -r requirements.txt
.venv/Scripts/python.exe -m unittest discover -s tests -v
```

On a public checkout, the tests needing the exact V7 text are skipped with a message. The mock provider tests and public-release tests still run. With the authorized corpus and local evidence restored, the following commands verify the corpus, recreate a dry-run manifest, and rebuild the detailed Portuguese article package from the saved responses.

```sh
python -m src validate
python -m src dry-run --seed 42
python scripts/build_article.py
```

The detailed build uses the archived original corpus, manifests, journals and adjudication diagnostics. The public release supports numerical reproduction. Inspecting quotations, reapplying the judge rules to raw responses or checking semantic equivalence requires authorized access to the original evidence. See the [evidence inventory and redistribution review](PUBLICATION.md).

For an independently authorized live replication, use [the example configuration](data/configuration.example.json), load provider credentials into the process environment and inspect the commands with `python -m src --help`. The protocol requires documented free availability, a successful external synthetic test, human approval of the corpus and a frozen configuration before collection. The primary conclusions here use the archived run rather than a fresh inference run.

## Limitations

The corpus is a small, intentionally selected sample of English-language requirements. Variants and repetitions share base requirements. The results are descriptive and should be interpreted at that level. Results may depend on the prompt, model version, inference configuration and the criterion used to flag supporting evidence. The two providers used the same logical judge model through different infrastructure. Review flags and classification discrepancies require independent human examination. No claim of causal effect, statistical significance, or comparative model superiority is made.

## Publication

Use the [release checklist and GitHub commands](PUBLICATION.md) for `llm-requirements-completeness-study`. The source dataset, its DOI, and the approved research references are documented in the [methodology](METHODOLOGY.md).
