from xml.sax.saxutils import escape


def bars(path, title, items):
    """Write a standalone SVG with an explicit numerator and denominator per row."""
    width, start, axis = 950, 255, 450
    height = 105 + 27 * len(items)
    svg = [
        f'<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 {width} {height}" role="img" aria-labelledby="title">',
        f'<title id="title">{escape(title)}</title>',
        '<style>text{font:13px sans-serif;fill:#17283b}.title{font:bold 19px sans-serif}</style>',
        '<rect width="100%" height="100%" fill="white"/>',
        f'<text class="title" x="15" y="26">{escape(title)}</text>',
    ]
    for tick in range(0, 101, 25):
        x = start + axis * tick / 100
        svg.append(f'<path d="M{x} 56V{height - 17}" stroke="#dce4ed"/>')
        svg.append(f'<text x="{x}" y="49" text-anchor="middle">{tick}%</text>')
    for index, (label, proportion, numerator, denominator, note) in enumerate(items):
        y = 76 + index * 27
        svg.append(f'<text x="15" y="{y + 4}">{escape(label)}</text>')
        if proportion is not None:
            svg.append(f'<rect x="{start}" y="{y - 8}" width="{axis * proportion:.2f}" height="15" fill="#246194"/>')
        ratio = "NA" if proportion is None else f"{proportion:.1%}"
        detail = f"{ratio} ({numerator}/{denominator}) {note}"
        svg.append(f'<text x="{start + axis + 16}" y="{y + 4}">{escape(detail)}</text>')
    svg.append("</svg>")
    path.write_text("\n".join(svg) + "\n", encoding="utf-8")


def plots(target, behavior, quality, consistency):
    bars(target / "rq1_behavior.svg", "RQ1 · Comportamentos por modelo e categoria", [
        (f"{row['model']} / {row['category']} / {row['behavior']}", row["proportion"], row["n"],
         row["denominator"], f"perdas {row['losses']}") for row in behavior
    ])
    metrics = {"input_preserved": "preservação", "unsupported_additions": "adições"}
    groups = {"control": "controle", "variant": "variante"}
    bars(target / "rq1_quality.svg", "RQ1 · Preservação e adições externas", [
        (f"{row['model']} / {groups[row['group']]} / {metrics[row['metric']]}", row["proportion"], row["n"],
         row["denominator"], f"perdas {row['losses']}") for row in quality
    ])
    bars(target / "rq2_consistency.svg", "RQ2 · Consistência entre rodadas", [
        entry
        for row in consistency if row["category"] == "all"
        for entry in (
            (f"{row['model']} / comportamental", row["behavior_proportion"], row["behavior_same"],
             row["behavior_denominator"], f"perdas {row['behavior_losses']}"),
            (f"{row['model']} / semântica", row["semantic_proportion"], row["semantic_equivalent"],
             row["semantic_denominator"], f"pend. {row['semantic_pending_review']} / ind. {row['semantic_indeterminate']}"),
        )
    ])
