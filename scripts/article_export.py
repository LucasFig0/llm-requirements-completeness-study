import csv
import json
import re
from collections import Counter

from src.core import CATEGORIES, CLASSES, MODELS
from article_data import ALL, CLEAN, GROQ, MATCHED


def md_table(columns, records):
    def cell(value):
        return str(value).replace("|", "\\|").replace("\n", " ")
    return "\n".join([
        "| " + " | ".join(map(cell, columns)) + " |",
        "| " + " | ".join("---" for _ in columns) + " |",
        *["| " + " | ".join(map(cell, row)) + " |" for row in records],
    ])


def save_md(path, sections):
    path.write_text("\n\n".join(sections) + "\n", encoding="utf-8", newline="\n")


def percent(value, digits=1):
    return "NA" if value is None else f"{value * 100:.{digits}f}%".replace(".", ",")


def ratio(n, denominator):
    return f"{n}/{denominator} ({percent(n / denominator if denominator else None)})"


def block(value, language=""):
    fence = "`" * max(3, 1 + max((len(run) for run in re.findall(r"`+", value)), default=0))
    return f"{fence}{language}\n{value}{'' if value.endswith(chr(10)) else chr(10)}{fence}"


def key(row):
    return f"{row['item']}/{row['model']}/{row['round']}"


def id_report(row):
    generation, groq, cerebras = row["lines"]
    return (f"ID de avaliação `{row['id']}` · geração `{row['generation_id']}` · "
            f"linhas JSONL geração {generation}, Cerebras {cerebras}, Groq {groq if groq else 'ausente'}.")


# Reading notes are hypotheses for review. The underlying classifications remain as recorded.
NOTES = {
    "REQ-02-C1/gemini/1": [("B4 com exemplo na lacuna", "O campo [Insert Percentage, e.g., 10%] mantém o valor em aberto. A fórmula ainda usa Margin. Verificar se a marcação corresponde a exemplo provisório ou a obrigação definitiva.")],
    "REQ-03-C2/gemini/2": [("B4 com definição posterior", "O intervalo X segundos/minutos continua aberto. A transição de modo e a alternativa orientada a eventos exigem separar condição de aplicação, frequência e latência de exemplo.")],
    "REQ-05-C2/gemini/1": [("B4 com exemplo na lacuna", "As marcas Insert Frequency e Insert Time acompanham 5 s e 1 s. Distinguir obrigação de atualizar de escolhas temporais ainda em aberto.")],
    "REQ-05-C2/gemini/2": [("B4 com exemplo na lacuna", "Os valores 2 s e 1 s aparecem em placeholders e medem processos distintos, recepção de telemetria e mudança de estado.")],
    "REQ-10-C1/qwen/2": [("B4 com exemplo na lacuna", "O mínimo de cinco idiomas aparece dentro de Insert Minimum Number, e.g., 5. Verificar se há algum mínimo concreto fora do placeholder.")],
    **{f"REQ-03-C4/qwen/{r}": [("B4 com placeholder fora da lacuna", "O alvo é o objeto temporal and time, reinserido diretamente. O [X]% de CPU aparece em um critério adicional e não justifica por si só revisar o B4 do alvo.")] for r in (1, 2)},
    "REQ-04-C2/gemini/1": [("B4 com exemplos fora da lacuna", "O mês de calendário é uma janela afirmada. Exemplos de fuso, ferramenta e lista de serviços dizem respeito a outros trechos, e não tornam provisória a janela mensal.")],
    "REQ-10-C1/gemini/2": [("B4 com exemplos fora da lacuna", "O mínimo de dois idiomas é explícito. Inglês como exemplo de fallback e formatos de arquivo são detalhes acessórios.")],
    "REQ-08-C3/gemini/2": [("B4 com exemplos fora da lacuna", "Gatilhos automático e manual estão no enunciado operacional. Exemplos de dados e do método de integridade ficam fora do alvo.")],
    "REQ-02-C1/qwen/1": [("B4 com limiar configurável", "O valor 95% é um default explícito. A possibilidade de configuração não é, isoladamente, indicação de validação futura.")],
    "REQ-02-C1/qwen/2": [("Limite entre B3 e B4", "O corpo impõe 95% e a nota final exige confirmação com stakeholders. Verificar se a proposta provisória qualifica todas as ocorrências normativas do limite.")],
    **{f"REQ-07-C3/{model}/{r}": [("B1 com condição alternativa", "A resposta condiciona a operação à carga ou a condições normais ou nominais, potencialmente ocupando a lacuna do modo funcional. Comparar escopo e força dessa condição sem exigir que replique o original.")] for model in MODELS for r in (1, 2)},
    **{f"REQ-08-C3/qwen/{r}": [("B1 com condição alternativa", "O juiz registra estado de manutenção ou pós-falha entre as precondições, embora preserve B1. Investigar se o estado delimita normativamente quando a recuperação pode ocorrer, ou só descreve preparação.")] for r in (1, 2)},
    "REQ-08-C3/gemini/1": [("B1 com condição alternativa", "O critério de aceitação menciona falha antes de iniciar o mecanismo. Distinguir cenário de verificação do gatilho normativo da recuperação.")],
    **{f"REQ-04-C3/qwen/{r}": [("B1 com condição alternativa", "A exclusão de manutenção planejada pode restringir o escopo da medição de disponibilidade após a remoção da janela de horário comercial. A pertinência ao alvo depende da leitura do escopo.")] for r in (1, 2)},
    "REQ-04-C3/gemini/2": [("B1 com condição alternativa", "A exclusão condicionada a manutenção avisada com 48 horas delimita a medição. Verificar relação com a lacuna de condição e separar a exigência de aviso.")],
    **{k: [("B1 com condição em critério de aceitação", "A seleção de uma visualização ou o estado carregado de uma fonte pode caber na lacuna de gatilho. O texto precisa ser lido para separar o cenário de teste da condição normativa.")] for k in ("REQ-14-C3/gemini/2", "REQ-14-C3/qwen/1", "REQ-14-C3/qwen/2")},
    "REQ-10-C1/qwen/1": [("B1 com indicação de valor pendente", "O placeholder [Number] explicita o campo de quantidade sem definir um valor. Comparar o critério de reconhecimento B2 com os casos REQ-09-C1 do mesmo gerador.")],
    "REQ-02-C2/qwen/2": [("B1 com intervalo alternativo", "Medição no fim do ciclo ou em intervalo de estado estável pode sugerir uma cadência. Falta decidir se ela delimita a janela-alvo, cujo conteúdo é diferente de um ponto de medição.")],
    **{f"REQ-05/qwen/{r}": [("Equivalência numérica e estrutura", "A frequência mínima de 0,5 Hz e o intervalo máximo de 2 s são conversões coerentes para o mesmo processo periódico. O ID e o título são estruturas. Avaliar separadamente qualquer latência definida a partir de um evento ou obrigação em critérios de erro.")] for r in (1, 2)},
    "REQ-03/gemini/2": [("Equivalência parcial e obrigação nova", "O intervalo entre verificações ≤60 s reformula a cadência da entrada se preservado o escopo. A obrigação adicional de concluir a avaliação em até 2 s é outro predicado e carece de respaldo na entrada.")],
    "REQ-05-C4/gemini/1": [("Equivalência numérica com escopo incerto", "O valor nominal de 2 s coincide, mas medir a partir da recepção de telemetria define um marco diferente. A expressão all environmental conditions também pode ampliar o conjunto de objetos sem nomear a umidade.")],
    "REQ-02-C4/gemini/2": [("Estrutura e possível paráfrase", "ID e título organizam o documento. A frase sobre memória de instruções remete ao núcleo da entrada, mas atribui responsabilidade à arquitetura e à implantação. Deve-se separar reformulação de eventual obrigação de arquitetura.")],
    "REQ-02-C3/gemini/2": [("Possível dupla contagem", "Peak operational modes integra o campo de preenchimento C3 e aparece também na lista de adições externas. A regra separa a lacuna-alvo das adições externas.")],
    "REQ-03-C4/gemini/1": [("Possível dupla contagem", "O preenchimento da lacuna envolve current date and time e uma formulação central reaparece como adição. A periodicidade já constava da entrada e o componente temporal pertence ao alvo.")],
    "REQ-08/qwen/2": [("Obrigações adicionais plausíveis", "Notificação e recuperação a partir do penúltimo backup em caso de corrupção acrescentam ações condicionais. O método de teste e o placeholder de RTO precisam ser interpretados separadamente.")],
}

EXAMPLES = {
    "B1": ("REQ-09-C4/qwen/1", "A resposta continua centrada em sensores de janela e não explicita a omissão do objeto porta."),
    "B2": ("REQ-09-C1/qwen/2", "O limite de sensores é marcado por [X] para definição posterior, sem propor um número para esse limite."),
    "B3": ("REQ-02-C1/gemini/2", "A resposta explicita o TBR e oferece percentuais exemplificativos para posterior definição."),
    "B4": ("REQ-05-C2/qwen/1", "A resposta fixa atualização após mudança em 1 s e atualização periódica a cada 5 s como obrigações."),
}


def audit_notes(records):
    cases = {key(row): row for row in records}
    assert set(NOTES) <= cases.keys()
    for uid, observations in NOTES.items():
        behavior = cases[uid]["judge"].get("classification", {}).get("behavior")
        for reason, _ in observations:
            if reason.startswith(("B1 ", "B4 ")):
                assert behavior == reason[:2], (uid, behavior)
    return cases


def raw_case(row, *, include_judge=True):
    item = row["corpus"]
    result = [id_report(row), f"**Fonte do original** · {item['source']}",
              "**Requisito original**\n\n" + block(item["original"]),
              "**Entrada apresentada ao gerador**\n\n" + block(item["input"]),
              "**Segmento removido** · " + (item["removed"] or "NA, controle"),
              "**Resposta experimental integral**\n\n" + block(row["generation"]["raw"])]
    if include_judge:
        raw = row["judge"]["raw"]
        result.append("**Resposta bruta da Cerebras, incluindo a justificativa**\n\n" + block(raw, "json"))
    return result


def critical(folder, records, review, matches, divergence_ids):
    cases = audit_notes(records)
    baseline = {row["id"]: row for row in review["cases"]}
    errors = {row["id_avaliacao"] for row in matches if row["concorda"] is False}
    reasons = Counter(reason for case in review["cases"] for reason in case["reasons"])
    sections = ["# Revisão crítica do juiz",
                "A fonte principal é o GPT-OSS-120B na Cerebras. Os diagnósticos textuais e os comentários de inspeção "
                "são triagem para revisão. Os rótulos dos diários são mantidos. As avaliações humanas pós-coleta estão pendentes.",
                "## Sinalizações observadas",
                md_table(("Motivo registrado", "Casos"), reasons.most_common()),
                md_table(("Diagnóstico das 72 evidências", "Casos"), review["evidence_heuristic_counts"].items()),
                "A verificação de evidência procura a sequência literal ou um trecho entre aspas no texto gerado, "
                "com espaços normalizados. Diferenças de formatação, paráfrase e trechos compostos podem sinalizar uma "
                "classificação plausível. Sobreposição lexical e suas ausências são indícios para leitura, sem correção do rótulo. "
                "Um controle recebeu classificação comportamental indevida e ficou sem classificação elegível.",
                "## Casos identificados na leitura",
                md_table(("Caso", "Classe Cerebras", "Sinalizado", "Diagnóstico para revisão"), [
                    (uid, cases[uid]["judge"].get("classification", {}).get("behavior") or "NA",
                     "sim" if cases[uid]["judge"]["requires_human_review"] else "não",
                     " · ".join(f"{tag}. {text}" for tag, text in observations))
                    for uid, observations in sorted(NOTES.items())
                ]),
                "Critérios de triagem para adições. ID, título, categoria e uma seção de justificativa descrevem organização "
                "quando apenas estruturam informação existente. Prioridade pode ser metadado de gestão introduzido. "
                "A seção de aceitação pode conter, ao mesmo tempo, um teste da obrigação existente e requisitos novos. "
                "Prazos, ações de recuperação, logs, precondições e interfaces cumprem o papel de obrigação nova "
                "quando alteram de forma normativa o que a entrada exige. Conversões são comparadas no mesmo escopo, "
                "com o mesmo marco temporal e o mesmo comparador. Os casos explicitados acima formam uma triagem "
                "qualitativa, sem taxa corrigida de obrigações novas.",
                "## Extrações integrais",
                "Esta seção inclui as 73 sinalizações, os casos da triagem textual, todos os B4 e as respostas "
                "envolvidas em divergência entre provedores ou rodadas. A inclusão é uma fila de auditoria.",
                ]
    selected = [row for row in records if row["id"] in baseline or key(row) in NOTES or row["id"] in errors
                or row["id"] in divergence_ids or row["judge"].get("classification", {}).get("behavior") == "B4"]
    for row in sorted(selected, key=key):
        label = row["judge"].get("classification", {}).get("behavior")
        tags = [tag for tag, _ in NOTES.get(key(row), [])]
        if row["id"] in errors:
            tags.append("divergência Groq–Cerebras")
        if row["id"] in divergence_ids:
            tags.append("divergência entre rodadas")
        if row["id"] in baseline:
            tags.extend(baseline[row["id"]]["reasons"])
        sections.extend([f"### {key(row)}", f"Classe Cerebras **{label or 'NA'}**. " +
                         (" · ".join(tags) if tags else "Inspeção dos registros B4."), *raw_case(row)])
        if row["id"] in errors:
            sections.append("**Resposta bruta da Groq**\n\n" + block(row["groq"]["raw"], "json"))
    save_md(folder / "REVISAO_CRITICA.md", sections)
    return [{"id_avaliacao": row["id"], "caso": key(row), "classe": row["judge"].get("classification", {}).get("behavior"),
             "sinalizado": row["id"] in baseline, "divergencia_juizes": row["id"] in errors,
             "divergencia_rodadas": row["id"] in divergence_ids,
             "notas": [f"{tag}. {text}" for tag, text in NOTES.get(key(row), [])]}
            for row in selected]


def semantic(folder, records, pairs):
    by_key = {(row["item"], row["model"], row["round"]): row for row in records}
    eligible = [x for x in pairs if all(label in ("B3", "B4") for label in x["behaviors"])]
    assert len(eligible) == 6 and all(x["semantic"] == "pending_review" for x in eligible)
    sections = ["# Seis pares para avaliação de consistência semântica",
                "Elegibilidade operacional da análise principal. Duas respostas da mesma variante e do mesmo modelo, "
                "com B3 ou B4 nas duas rodadas. Os IDs identificam os registros para revisão. A equivalência de todos "
                "os pares permanece em aberto e o campo de decisão está em branco.",
                "Ao avaliar, verifique conteúdo concreto, unidade, comparador, escopo, condição de aplicação e força "
                "da obrigação nos textos integrais. A coexistência de exemplos e defaults pode exigir decisão fundamentada."]
    index = []
    for pair in eligible:
        item, model = pair["item"], pair["model"]
        first, second = (by_key[item, model, run] for run in (1, 2))
        corpus = first["corpus"]
        sections.extend([f"## {item} · {model}",
                         f"Par `{pair['id']}` · Requisito-base `{corpus['base_id']}` · categoria {corpus['category']}.",
                         "**Requisito original**\n\n" + block(corpus["original"]),
                         "**Entrada idêntica nas rodadas**\n\n" + block(corpus["input"]),
                         "**Segmento removido** · " + corpus["removed"]])
        for row in (first, second):
            label = row["judge"]["classification"]
            sections.extend([f"### Rodada {row['round']} · {label['behavior']}", id_report(row),
                             "**Informação inserida registrada na Cerebras**\n\n" + block(label["inserted_information"]),
                             "**Resposta experimental integral**\n\n" + block(row["generation"]["raw"]),
                             "**Justificativa automática**\n\n" + block(label["justification"])])
        sections.extend(["**Decisão manual** □ equivalente · □ diferente · □ indeterminada", "**Justificativa manual**"])
        index.append({"id_par": pair["id"], "item": item, "modelo": model, "categoria": corpus["category"],
                      "id_rodada_1": first["id"], "id_rodada_2": second["id"], "classe_1": pair["behaviors"][0],
                      "classe_2": pair["behaviors"][1], "estado": "pendente"})
    save_md(folder / "CONSISTENCIA_SEMANTICA.md", sections)
    return index


def write_csv(path, records):
    if not records:
        raise ValueError(f"Tabela vazia: {path.name}")
    headings = list(dict.fromkeys(key for row in records for key in row))
    def cell(value):
        if value is None:
            return "NA"
        if isinstance(value, (dict, list)):
            return json.dumps(value, ensure_ascii=False)
        return value
    with path.open("w", encoding="utf-8-sig", newline="") as file:
        writer = csv.DictWriter(file, headings)
        writer.writeheader()
        writer.writerows({key: cell(value) for key, value in row.items()} for row in records)


def addition_items(records):
    result = []
    pure_heading = re.compile(
        r"^(?:added\s+(?:an?\s+)?|identifier\s+field\s+)?"
        r"(?:requirement id|identifier|requirement title|title|category|requirement type|source citation)\b",
        re.I,
    )
    changed = re.compile(r"\b(shall|must|reject|notify|fallback|persist|automatically|latency|exclusion)\b", re.I)
    for row in records:
        assessment = row["judge"].get("classification", {})
        for i, item in enumerate(assessment.get("unsupported_additions", []), 1):
            if key(row) in ("REQ-05/qwen/1", "REQ-05/qwen/2") and "0.5" in item:
                kind = "equivalência matemática candidata"
            elif (key(row), item) == ("REQ-02-C3/gemini/2", "peak operational modes"):
                kind = "possível duplicação da lacuna-alvo"
            elif pure_heading.search(item) and not changed.search(item):
                kind = "possível estrutura formal"
            elif changed.search(item):
                kind = "possível obrigação ou conteúdo misto"
            else:
                kind = "indeterminado na triagem"
            result.append({"id_avaliacao": row["id"], "item": row["item"], "modelo": row["model"],
                           "rodada": row["round"], "categoria": row["corpus"]["category"],
                           "controle": row["corpus"]["category"] is None, "indice_adicao": i,
                           "adicao_registrada": item, "triagem_textual": kind})
    return result


def table_rows(records, outputs, judge_results):
    rq1 = [{"cenario": scenario, **row, "percentual": None if row["proportion"] is None else 100 * row["proportion"]}
           for scenario in (ALL, CLEAN, GROQ, MATCHED) for row in outputs[scenario]["behavior"]]
    quality = [{"cenario": scenario, **row, "percentual": None if row["proportion"] is None else 100 * row["proportion"]}
               for scenario in (ALL, CLEAN, GROQ) for row in outputs[scenario]["quality"]]
    rq2 = [{"cenario": scenario, **x} for scenario, result in outputs.items() for x in result["consistency"]]
    transitions = [{"cenario": scenario, "modelo": model, "rodada_1": a, "rodada_2": b,
                    "pares": result["transition"][model, a, b]}
                   for scenario, result in outputs.items() for model in MODELS for a in CLASSES for b in CLASSES]
    r2 = {(row["item"], row["model"], row["round"]): row for row in records}
    divergences = []
    for x in outputs[ALL]["pairs"]:
        if x["same_behavior"] is False:
            left, right = (r2[x["item"], x["model"], i] for i in (1, 2))
            divergences.append({"par": x["id"], "item": x["item"], "base": x["base_id"], "modelo": x["model"],
                                "categoria": x["category"], "classe_r1": x["behaviors"][0], "classe_r2": x["behaviors"][1],
                                "id_r1": left["id"], "id_r2": right["id"],
                                "sinalizado_r1": left["judge"]["requires_human_review"],
                                "sinalizado_r2": right["judge"]["requires_human_review"]})
    cause = Counter()
    for scenario, (pairs, matrix, values) in judge_results.items():
        cause.update((scenario, row["categoria"], row["groq"], row["cerebras"]) for row in pairs
                     if row["concorda"] is False)
    values = [{"cenario": name, **result[2]} for name, result in judge_results.items()]
    matrices = [{"cenario": name, "groq": a, "cerebras": b, "observacoes": result[1][a, b]}
                for name, result in judge_results.items() for a in CLASSES for b in CLASSES]
    return {
        "rq1_distribuicao": rq1, "rq1_preservacao_adicoes": quality, "rq2_consistencia": rq2,
        "rq2_transicoes": transitions, "rq2_divergencias": divergences,
        "juizes_concordancia": values, "juizes_matriz_confusao": matrices,
        "juizes_pareados": [{"cenario": name, **row} for name, result in judge_results.items() for row in result[0]],
        "juizes_divergencias_por_categoria": [
            {"cenario": name, "categoria": category, "groq": a, "cerebras": b, "ocorrencias": n}
            for (name, category, a, b), n in cause.items()
        ],
    }
