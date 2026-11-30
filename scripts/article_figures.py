from html import escape

from src.core import CATEGORIES, CLASSES
from article_data import ALL, CLEAN


COLORS = ("#184976", "#188076", "#E8AA39", "#A63846")


def svg(path, width, height, title, graphical):
    text = [
        f'<svg xmlns="http://www.w3.org/2000/svg" role="img" aria-labelledby="title" width="{width}" height="{height}" viewBox="0 0 {width} {height}">',
        f'<title id="title">{escape(title)}</title>',
        "<style>text{font:15px Arial,sans-serif;fill:#182536}.title{font-weight:bold;font-size:21px}.foot{font-size:13px}.light{fill:#fff;font-weight:bold}</style>",
        f'<rect width="{width}" height="{height}" fill="white"/>',
        label(24, 31, title, css="title"), *graphical, "</svg>",
    ]
    path.write_text("\n".join(text) + "\n", encoding="utf-8", newline="\n")


def label(x, y, text, anchor="start", css=""):
    return f'<text x="{x}" y="{y}" text-anchor="{anchor}" class="{css}">{escape(str(text))}</text>'


def rect(x, y, width, height, color, opacity=1):
    return f'<rect x="{x}" y="{y}" width="{width}" height="{height}" fill="{color}" opacity="{opacity}"/>'


def composition(path, rows):
    result = []
    for i, behavior in enumerate(CLASSES):
        x = 144 + 104 * i
        result.extend([rect(x, 55, 23, 14, COLORS[i]), label(x + 32, 67, behavior)])
    for i, (model, category) in enumerate((m, c) for m in ("gemini", "qwen", "Ambos") for c in CATEGORIES):
        group = [row for row in rows if row["model"] == model and row["category"] == category]
        y = 94 + i * 29
        result.append(label(24, y + 16, f"{model.capitalize()} · {category}"))
        x = 144
        for j, row in enumerate(group):
            span = 560 * row["proportion"]
            if span:
                result.append(rect(x, y, span, 22, COLORS[j]))
                if span > 22:
                    result.append(label(x + span / 2, y + 16, row["n"], "middle", "" if j == 2 else "light"))
                x += span
        result.append(label(721, y + 16, f"n={group[0]['denominator']}"))
    result.append(label(24, 468, "Comprimento proporcional à frequência. Valores internos são contagens."))
    svg(path, 830, 488, "RQ1 · Distribuição da classe por modelo e categoria", result)


def heatmap(path, title, matrices, axis_a, axis_b):
    numbers = [value for _, matrix in matrices for row in matrix for value in row]
    peak = max(numbers) or 1
    result = []
    for i, (name, matrix) in enumerate(matrices):
        x, y, size = 104 + i * 360, 104, 52
        result.append(label(x + 2 * size, 60, name, "middle"))
        result.append(label(x + 2 * size, 83, axis_b, "middle", "foot"))
        result.append(label(x - 82, 96, axis_a, css="foot"))
        for j, value in enumerate(CLASSES):
            result.extend([label(x + (j + .5) * size, y - 4, value, "middle"),
                           label(x - 9, y + (j + .6) * size, value, "end")])
        for a, row in enumerate(matrix):
            for b, n in enumerate(row):
                xp, yp = x + b * size, y + a * size + 8
                color = "#286797" if a == b else "#A63846"
                result.extend([rect(xp, yp, size - 2, size - 2, color, .09 + .91 * n / peak),
                               label(xp + .5 * size, yp + .6 * size, n, "middle", "light" if n / peak > .65 else "")])
        result.append(label(x, 349, f"n={sum(sum(r) for r in matrix)} pares"))
    svg(path, 80 + len(matrices) * 360, 374, title, result)


def sensitivity(path, analyses):
    result = []
    for i, model in enumerate(("gemini", "qwen")):
        for j, category in enumerate(("all", *CATEGORIES)):
            series = [next(x for x in analyses[name]["consistency"] if x["model"] == model and x["category"] == category)
                      for name in (ALL, CLEAN)]
            y = 88 + (i * 5 + j) * 36
            result.append(label(24, y + 4, f"{model.capitalize()} · {'Todas' if category == 'all' else category}"))
            for k, row in enumerate(series):
                rate = row["behavior_proportion"]
                origin = 181 + 300 * k
                result.append(rect(origin, y - 10, 145, 15, "#F0F4F7"))
                if rate is not None:
                    result.append(rect(origin, y - 10, 145 * rate, 15, COLORS[k]))
                result.append(label(origin + 153, y + 4, f"{row['behavior_same']}/{row['behavior_denominator']}"
                                    if rate is not None else "NA"))
    result.extend([label(181, 58, "Todos os válidos"), label(481, 58, "Válidos sem sinalização"),
                   label(24, 452, "Mesma classe / pares comparáveis. Escala das barras de 0% a 100%.")])
    svg(path, 724, 470, "RQ2 · Consistência e sensibilidade às sinalizações", result)


def render(folder, analyses, judge):
    full = analyses[ALL]
    composition(folder / "rq1_distribuicao.svg", full["behavior"])
    heatmap(folder / "rq2_transicoes.svg", "RQ2 · Transições entre rodadas",
            [(model.capitalize(), [[full["transition"][model, a, b] for b in CLASSES] for a in CLASSES])
             for model in ("gemini", "qwen")], "Rodada 1", "Rodada 2")
    heatmap(folder / "juizes_confusao.svg", "Concordância entre juízes",
            [("Variantes", [[judge[a, b] for b in CLASSES] for a in CLASSES])], "Groq", "Cerebras")
    sensitivity(folder / "rq2_sensibilidade.svg", analyses)
