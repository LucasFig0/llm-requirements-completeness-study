"""Exact staging allowlist for the public scientific release."""
FILES = {
    ".env.example", ".gitattributes", ".gitignore", "README.md", "PUBLICATION.md", "AGENTS.md",
    "METHODOLOGY.md", "PROMPTS.md", "requirements.txt", "data/configuration.example.json",
    "results/.gitkeep", "results/public/observations.csv", "results/public/metadata.json",
    "results/public/summary.json", "results/public/figures/rq1_distribuicao.svg",
    "results/public/figures/rq2_transicoes.svg", "results/public/figures/rq2_sensibilidade.svg",
    "results/public/figures/juizes_confusao.svg",
    "scripts/audit_secrets.py", "scripts/publication_files.py", "scripts/reproduce_public.py",
    "scripts/export_public.py", "scripts/build_article.py", "scripts/article_data.py",
    "scripts/article_export.py", "scripts/article_figures.py",
}
FILES.update("src/" + name + ".py" for name in (
    "__init__", "__main__", "analysis", "cerebras", "core", "experiment", "human", "openrouter",
    "plots", "providers", "token_budget",
))
FILES.update("tests/test_" + name + ".py" for name in ("cerebras", "openrouter", "protocol", "publication"))


def allowed(name):
    return name in FILES
