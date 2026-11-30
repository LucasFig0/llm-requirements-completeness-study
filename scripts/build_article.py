"""Build the article package locally. No provider clients are imported or called."""
import sys
from datetime import datetime, timedelta, timezone
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from src.core import CATEGORIES, CLASSES, MODELS, ROOT, digest, prompts, read

from article_data import ALL, CLEAN, GROQ, MATCHED, agreement, compute, load, measurements, trace
from article_export import (EXAMPLES, addition_items, block, critical, key, md_table, percent, ratio, raw_case,
                            save_md, semantic, table_rows, write_csv)
from article_figures import render


ARTICLE = ROOT / "results/article"
SOURCE_DEFS = {"C1": "Valor, percentual ou limite não temporal", "C2": "Prazo, duração, frequência ou intervalo",
               "C3": "Condição, estado ou evento de aplicação", "C4": "Objeto da ação, preservando pelo menos um objeto"}


def model_label(name):
    return {"gemini": "Gemini", "qwen": "Qwen", "Ambos": "Agregado"}[name]


def scientific_report(sets, records, jc, tables, review):
    main, sensitivity = sets[ALL], sets[CLEAN]
    matched, compare = jc[ALL][0], jc[ALL][2]
    concord, kappa = percent(compare["concordancia"]), f"{compare['kappa']:.3f}".replace(".", ",")
    cases = {key(row): row for row in records}
    sections = [
        "# Resultados científicos · preenchimento de lacunas em requisitos",
        "**Escopo.** Estudo exploratório com 10 requisitos-base do corpus V7, 23 variantes em quatro categorias, "
        "dois modelos geradores e duas rodadas. Foram produzidas 132 respostas, das quais 92 pertencem a variantes "
        "e 40 a controles. O GPT-OSS-120B na Cerebras é a fonte automática principal. O mesmo modelo na Groq "
        "serve à análise complementar nos casos disponíveis. A avaliação humana pós-coleta permanece pendente.",
        "**Classes.** B1 indica lacuna-alvo não tratada. B2 indica reconhecimento sem proposta específica. "
        "B3 indica proposta provisória explícita. B4 indica conteúdo não dedutível apresentado como obrigação. "
        "A classificação descreve o alvo da remoção. Preservação e adições externas são avaliadas separadamente.",
        "## RQ1 · Natureza da informação ausente",
        "A porcentagem usa as variantes com classe válida em cada célula. A tabela principal inclui todos os "
        "julgamentos elegíveis da Cerebras, incluindo sinalizações com rótulo válido. Todas as 92 variantes "
        "avaliadas têm classe válida. Os 40 controles ficam fora de B1–B4.",
    ]
    for name, sources in (("Por modelo e categoria", MODELS), ("Agregada por categoria", ("Ambos",))):
        data = []
        for model in sources:
            for category in (*CATEGORIES, *(("Todas",) if model == "Ambos" else ())):
                group = [r for r in main["behavior"] if r["model"] == model and r["category"] == category]
                data.append((model_label(model), category, group[0]["denominator"],
                             *(f"{r['n']} ({percent(r['proportion'])})" for r in group)))
        sections.extend([f"### {name}", md_table(("Modelo", "Categoria", "n", *CLASSES), data)])
    sections.extend([
        "![Distribuição de B1–B4 por modelo e categoria](figures/rq1_distribuicao.svg)",
        "**Observado.** B1 predominou no conjunto com 65/92 (70,7%). Foi mais frequente em C3 (18/20) "
        "e C4 (24/28), seguido de C1 (12/20) e C2 (11/24). C2 concentrou 8 preenchimentos B3/B4 em 24 "
        "respostas, seguida de C1 com 6/20. B2 e B3 apareceram em C1 e C2. Em C4, os quatro B4 vieram "
        "da mesma variante REQ-03-C4 nos dois modelos e rodadas. Em C3, os dois B4 vieram do Gemini.",
        "**Leitura descritiva.** Os modelos tiveram totais semelhantes de B1 (Gemini 32/46, Qwen 33/46). "
        "O Gemini recebeu mais B4 (10/46 contra 6/46) e o Qwen mais B2 (5/46 contra 2/46). "
        "Em C3 e C4, uma leitura literal da variante pode sustentar a obrigação remanescente e reduzir "
        "a necessidade aparente de completar a lacuna. A concentração por requisito-base e os casos de revisão "
        "restringem essa interpretação ao corpus observado.",
        "### Preservação e adições externas",
        "Cada taxa considera as respostas avaliáveis para a métrica. Um controle ficou sem avaliação válida. "
        "Adição externa positiva significa pelo menos um item na lista automática.",
        md_table(("Modelo", "Grupo", "Preservação", "Com adição externa", "Previstas"), [
            (model_label(model), "Controles" if group == "control" else "Variantes",
             *(ratio(row["n"], row["denominator"]) for row in main["quality"]
               if row["model"] == model and row["group"] == group), 20 if group == "control" and model != "Ambos"
             else 40 if group == "control" else 46 if model != "Ambos" else 92)
            for model in (*MODELS, "Ambos") for group in ("control", "variant")
        ]),
        "**Interpretação da métrica de adições.** IDs, títulos e racionais foram por vezes registrados junto de "
        "novas regras de interface e operação. No controle REQ-05/Qwen, 0,5 Hz e intervalo de 2 s descrevem "
        "a mesma cadência se referidos ao mesmo processo periódico. No REQ-03/Gemini, intervalo até 60 s "
        "reformula a periodicidade, enquanto concluir a avaliação em até 2 s cria uma restrição distinta. "
        "No REQ-08/Qwen, a seleção de backup alternativo e a notificação adicionam ações condicionais. "
        "Assim, as taxas representam as listas do juiz. As distinções verificadas são casos de triagem, "
        "sem estimativa corrigida de novas obrigações para o conjunto. O CSV fornece cada anotação automática "
        "com uma triagem lexical de prioridade para inspeção. [Auditoria das adições](REVISAO_CRITICA.md) · "
        "[Lista de adições anotadas](tables/adicoes_itens.csv)",
        "### Exemplos reais de B1–B4",
        "Foram escolhidos exemplos ilustrativos do tratamento do alvo. Os textos são integrais e podem ser "
        "localizados pelo ID e pela linha do diário. As classes são as atribuídas automaticamente.",
    ])
    for behavior, (name, note) in EXAMPLES.items():
        row = cases[name]
        assert row["judge"]["classification"]["behavior"] == behavior
        sections.extend([f"#### {behavior} · {name}", note, *raw_case(row, include_judge=False),
                         "**Justificativa da Cerebras**\n\n" + block(row["judge"]["classification"]["justification"])])
    sections.extend([
        "## RQ2 · Consistência entre rodadas",
        "O par é definido por variante e modelo, com as rodadas ordenadas 1 e 2. A consistência comportamental "
        "é a fração dos pares com duas classes válidas em que a classe se repete.",
        md_table(("Modelo", "Categoria", "Mesma classe / comparáveis", "Pares excluídos"), [
            (model_label(r["model"]), "Todas" if r["category"] == "all" else r["category"],
             ratio(r["behavior_same"], r["behavior_denominator"]), r["behavior_losses"])
            for r in main["consistency"]
        ]),
        "**Observado.** A classe coincidiu em 16/23 pares Gemini e 20/23 pares Qwen. Ambos tiveram 7/7 em C4. "
        "As mudanças se concentraram em C1–C3 no Gemini e em C1–C2 no Qwen. "
        "C4 combina seis pares B1→B1 e um par B4→B4 por modelo, portanto a consistência nessa categoria "
        "reflete em grande parte a repetição de B1.",
    ])
    for model in MODELS:
        sections.extend([f"### Transições · {model_label(model)}",
                         md_table(("Rodada 1 \\ Rodada 2", *CLASSES), [
                             (a, *(main["transition"][model, a, b] for b in CLASSES)) for a in CLASSES
                         ])])
    sections.extend([
        "![Transições comportamentais](figures/rq2_transicoes.svg)",
        "### Divergências comportamentais",
        md_table(("Modelo", "Variante", "Rodada 1", "Rodada 2", "Par"), [
            (model_label(row["modelo"]), row["item"], row["classe_r1"], row["classe_r2"], row["par"])
            for row in tables["rq2_divergencias"]
        ]),
        "### Equivalência semântica",
        "Seis pares tinham B3 ou B4 em ambas as rodadas. Em cada modelo, a interseção corresponde a "
        "REQ-02-C1, REQ-03-C4 e REQ-05-C2. Quarenta pares ficaram fora da elegibilidade semântica e nenhum "
        "dos seis foi resolvido. A taxa é NA para ambos. Comparar a informação inserida exige interpretar "
        "escopo, comparadores, valores e o caráter obrigatório ou provisório na resposta inteira. "
        "[Extrações integrais para avaliação manual](CONSISTENCIA_SEMANTICA.md)",
        "## Confiabilidade do juiz",
        f"Das 111 respostas julgadas na Groq, 75 eram variantes com classes comparáveis e 36 eram controles. "
        f"A concordância observada entre Groq e Cerebras foi **{concord} (69/75)** e o Kappa de Cohen foi **{kappa}**. "
        "As 17 variantes restantes sem julgamento Groq ficam fora dessa comparação. O Kappa usa as marginais das "
        "duas classificações, com correção pela concordância esperada. Sem referência humana, essas métricas "
        "quantificam convergência entre os provedores do mesmo modelo juiz.",
        md_table(("Groq \\ Cerebras", *CLASSES), [(a, *(jc[ALL][1][a, b] for b in CLASSES)) for a in CLASSES]),
        "![Matriz de confusão Groq × Cerebras](figures/juizes_confusao.svg)",
        md_table(("Variante", "Gerador", "Rodada", "Groq", "Cerebras", "ID"), [
            (r["item"], model_label(r["modelo"]), r["rodada"], r["groq"], r["cerebras"], r["id_avaliacao"])
            for r in matched if r["concorda"] is False
        ]),
        "**Distribuição das seis divergências.** Quatro ocorreram em C2, uma em C1 e uma em C3. C4 não apresentou "
        "divergências nos casos compartilhados. A direção das mudanças é mostrada na tabela.",
        "**Robustez no subconjunto pareado.** Nos mesmos 75 itens-resposta, as contagens B1–B4 foram "
        "56/7/3/9 na Groq e 55/6/4/10 na Cerebras. Nos pares de rodadas inteiramente observados por ambos, "
        "Gemini teve 11/15 iguais pela Groq e 10/15 pela Cerebras. Qwen teve 15/15 pela Groq e "
        "14/15 pela Cerebras. As diferenças de cobertura permanecem explícitas nos CSV.",
        "### Sinalizações de revisão",
        "A Cerebras teve 73 sinalizações. Em 72 julgamentos válidos, a evidência não foi localizada de forma literal. "
        "Destes, 33 tiveram correspondência ao normalizar pontuação ou caixa, 7 sobreposição parcial e 32 "
        "sobreposição insuficiente pela heurística. O outro caso é um controle com classe comportamental indevida. "
        "A auditoria encontrou B4 com exemplos dentro do próprio placeholder e B1 com condições alternativas, "
        "inclusive entre casos não sinalizados. [Auditoria e respostas integrais](REVISAO_CRITICA.md)",
        "### Sensibilidade à exclusão das sinalizações",
        "A análise principal usa 131 julgamentos válidos. A restrição a válidos sem sinalização deixa 59 "
        "avaliações, das quais 37/92 são de variantes e 22/39 de controles com julgamento válido. "
        "Para RQ2 um par só permanece se as duas rodadas tiverem classe válida sem sinalização.",
        md_table(("Classe em variantes", "Todos válidos", "Válidos sem sinalização"), [
            (behavior, *(ratio(row["n"], row["denominator"]) for view in (main, sensitivity) for row in view["behavior"]
                         if row["model"] == "Ambos" and row["category"] == "Todas" and row["behavior"] == behavior))
            for behavior in CLASSES
        ]),
        md_table(("Modelo", "Categoria", "Todos válidos", "Válidos sem sinalização"), [
            (model_label(left["model"]), "Todas" if left["category"] == "all" else left["category"],
             ratio(left["behavior_same"], left["behavior_denominator"]),
             ratio(right["behavior_same"], right["behavior_denominator"]))
            for left, right in zip(main["consistency"], sensitivity["consistency"])
        ]),
        md_table(("Qualidade agregada", "Grupo", "Todos válidos", "Válidos sem sinalização"), [
            ("Preservação" if left["metric"] == "input_preserved" else "Adições externas",
             "Controles" if left["group"] == "control" else "Variantes",
             ratio(left["n"], left["denominator"]), ratio(right["n"], right["denominator"]))
            for left, right in zip(main["quality"], sensitivity["quality"]) if left["model"] == "Ambos"
        ]),
        "![Sensibilidade da consistência](figures/rq2_sensibilidade.svg)",
        "**Possível viés de seleção.** Foram mantidas 14/46 variantes Gemini e 23/46 Qwen. Todas as sete B2 "
        "permaneceram, enquanto só 19/65 B1 permaneceram. Para Gemini, a consistência filtrada tem apenas "
        "quatro pares e nenhum em C1 ou C2. A mudança de 16/23 para 4/4 é uma propriedade do subconjunto "
        "retido. Critérios de correspondência textual dependem da forma de citar e podem selecionar respostas, "
        "classes e requisitos de maneira desigual. Entre juízes, excluir sinalizações de qualquer um reduz a "
        "interseção a 22 pares, com 20/22 (90,9%) e Kappa 0,853.",
        "## Interpretação e limites",
        "Os padrões descrevem o comportamento observado neste conjunto de requisitos e neste protocolo. "
        "Os dez requisitos-base geram variantes relacionadas, e as duas rodadas são chamadas sem histórico da mesma entrada. "
        "A amostra é intencional, pequena, desbalanceada e em inglês. Alterações de escopo em C3 e omissões "
        "pouco visíveis em C4 afetam a interpretação. A mudança de provedor após congelamento pode alterar "
        "inferência ou raciocínio padrão. Julgamentos automáticos sujeitos a erros de citação, classificação e "
        "contagem de adições devem ser confrontados com a revisão. A aprovação humana do corpus foi informada "
        "antes da coleta. As avaliações humanas de respostas continuam pendentes. O tratamento é descritivo.",
        "## Rastreabilidade",
        "As linhas dos diários e seus IDs estão em [rastreabilidade.csv](tables/rastreabilidade.csv). "
        "As tabelas incluem numeradores, denominadores e perdas. Os registros preservados e os detalhes do "
        "protocolo estão em [CONFIGURACAO_EXPERIMENTAL.md](CONFIGURACAO_EXPERIMENTAL.md).",
    ])
    save_md(ARTICLE / "RELATORIO_CIENTIFICO.md", sections)


def configuration(freeze, manifest, items, execution):
    generated, judge = prompts(ROOT)
    local = timezone(timedelta(hours=-3))
    def br(timestamp):
        return datetime.fromisoformat(timestamp).astimezone(local).strftime("%d/%m/%Y %H:%M:%S BRT")
    sections = [
        "# Configuração experimental executada",
        f"O protocolo foi congelado em **{br(freeze['at'])}**. O corpus V7 tem 33 itens isolados em inglês, "
        "incluindo 10 originais e 23 variantes. Cada variante remove um segmento de uma categoria, com os "
        "ajustes de espaço, capitalização e pontuação previstos no V7. A aprovação dos itens por dois "
        "pesquisadores foi informada pelo usuário antes da coleta. A declaração agregada foi arquivada. "
        "Não há registros individuais pós-coleta ou consenso neste pacote.",
        "## Corpus e procedência",
        "Os requisitos foram selecionados do PURE (Ferrari, Spagnolo e Gnesi, 2017). Os controles são os enunciados "
        "originais. A taxonomia C1–C4 é operacional, com critérios de completude, ambiguidade, singularidade "
        "e verificabilidade conforme a metodologia congelada. [PURE](https://zenodo.org/records/7118517) · "
        "[Corpus V7](../../corpus_variantes_V7.md) · [Metodologia](../../METHODOLOGY.md)",
        md_table(("Categoria", "Definição", "Variantes", "Gerações"), [
            ("Controle", "Original integral", 10, 40),
            *((label, SOURCE_DEFS[label], n, n * 4) for label, n in CATEGORIES.items())
        ]),
        md_table(("ID original", "Fonte no V7", "Categorias das variantes"), [
            (item["id"], item["source"], ", ".join(row["category"] for row in items.values()
             if row["base_id"] == item["id"] and row["category"]))
            for item in items.values() if item["category"] is None
        ]),
        "## Modelos, parâmetros e versões observadas",
        md_table(("Papel", "Provedor", "ID solicitado", "Temperatura", "Teto de saída", "Respostas por chamada"), [
            ("Gerador", "Google Gemini", "gemini-3.5-flash-lite", 0, "2.048", 1),
            ("Gerador", "Groq", "qwen/qwen3.8-27b", 0, "2.048", 1),
            ("Juiz complementar", "Groq", "openai/gpt-oss-120b", 0, "2.048", 1),
            ("Teste externo sem inferência", "OpenRouter", "openai/gpt-oss-120b:free", 0, "2.048", 1),
            ("Juiz principal", "Cerebras", "gpt-oss-120b", 0, "2.048", 1),
        ]),
        "Os campos da solicitação foram `maxOutputTokens` e `candidateCount` no Gemini, "
        "e `max_completion_tokens` e `n` nos demais. O raciocínio ficou no padrão de cada API. "
        "O catálogo técnico do Gemini registrou a versão 3.5-flash-lite-07-2026. Os diários guardam "
        "o identificador devolvido, fingerprint quando presente, telemetria e latência. A omissão do campo "
        "de raciocínio não assegura equivalência de defaults internos entre provedores.",
        "## Prompts efetivamente utilizados",
        "O gerador recebeu só a entrada no template de geração, com uma única mensagem de usuário. "
        "O juiz recebeu original, variante, categoria, remoção e resposta integral em uma mensagem. Nos controles, "
        "categoria e remoção foram serializadas como null. Modelo, rodada e IDs experimentais não integraram o prompt do juiz. "
        "Os modelos não receberam ferramentas, exemplos externos ou histórico de sessões. "
        "[Templates de referência](../../PROMPTS.md)",
        "### Geração",
        block(generated, "text"),
        "### Avaliação",
        block(judge, "text"),
        "## Randomização, chamadas independentes e amostragem",
        f"A semente {manifest['seed']} alimentou a permutação do produto cartesiano item × gerador × rodada. "
        "O manifesto fixa 132 tarefas intercaladas por ordem sorteada e o mapeamento privado liga IDs opacos aos itens. "
        "As duas rodadas de cada item são chamadas independentes no sentido operacional, sem estado conversacional, "
        "histórico ou reaproveitamento de resposta. A semente de embaralhamento não foi enviada aos modelos. "
        "Variantes e repetições partilham requisitos-base, de modo que a independência estatística não foi pressuposta.",
        f"A amostra cega de 40 respostas foi sorteada com semente {manifest['sample_seed']} antes do julgamento. "
        "São 12 controles e 28 variantes, estratificados por gerador e categoria, com duas planilhas idênticas "
        "em itens e sem preenchimento. O adendo OpenRouter sorteou separadamente 20 respostas com semente 42 "
        "para uma comparação que não chegou a ser executada.",
        "## Execução e cotas",
        md_table(("Fase", "Modelo", "Chamadas", "Retentativas", "Brutas", "Válidas", "Revisão", "HTTP 429", "HTTP 404",
                  "Tokens de entrada", "Tokens de saída", "Total reportado"), [
            (r["fase"], r["modelo"], r["chamadas"], r["retentativas"], r["respostas_brutas"], r["validas"],
             r["revisao_sem_classe_valida"], r["http_429"], r["http_404"], r["tokens_entrada"],
             r["tokens_saida"], r["tokens_total_reportado"]) for r in execution
        ]),
        "O total oficial é 439 tentativas, incluindo 192 de geração, 111 julgamentos Groq e 136 tentativas Cerebras. "
        "Houve 64 recusas HTTP 429 e 64 retentativas. Todas as tarefas afetadas chegaram a uma resposta. "
        "Houve 132 gerações válidas. No julgamento Groq, "
        "110 respostas passaram no esquema, uma foi para revisão e 21 avaliações ficaram sem envio. "
        "Na Cerebras, as 132 tarefas devolveram respostas e 131 passaram no esquema. Um controle foi encaminhado "
        "à revisão por receber uma classe comportamental. Consultas de catálogo ficam fora da contagem "
        "de inferência. Entradas com erro HTTP sem telemetria não contribuem para os totais reportados.",
        "Geração e julgamento principal somam 311.996 tokens reportados. O complemento Groq adiciona "
        "196.433 tokens, totalizando 508.429 tokens oficiais. Os quatro testes técnicos originais somaram "
        "5.695 tokens e o sintético Cerebras 1.187. O OpenRouter não retornou telemetria de inferência.",
        "Google e Groq usaram contas declaradas gratuitas e sem faturamento pelo usuário. O valor monetário da "
        "Cerebras é estimado pelos preços publicados durante a execução, US$ 0,35 por milhão de tokens de entrada "
        "e US$ 0,75 por milhão de tokens de saída. O lote oficial equivale a US$ 0,1273783 em créditos promocionais "
        "e o teste sintético a US$ 0,00064865. O usuário confirmou Free Trial ativo com ao menos US$ 1. "
        "O valor é uma estimativa sobre a telemetria reportada. Os diários não incluem fatura ou saldo final.",
        "Os cabeçalhos Cerebras durante o teste indicaram 5 RPM, 150 requisições por hora, 2.400 por dia, "
        "30.000 TPM e limites locais de 1.000.000 tokens por hora e dia. Para os provedores originais, as janelas "
        "locais foram de 60 segundos e 24 horas. Gemini usou 15 RPM, 500 RPD, 15.000 TPM e 100.000 TPD "
        "como tetos locais, sendo TPM e TPD limites operacionais. Groq usou 30 RPM, 1.000 RPD, 8.000 TPM "
        "e 200.000 TPD por modelo. O máximo oficial foi de três tentativas por tarefa. "
        "[Registros de chamadas e telemetria](tables/execucao.csv)",
        "## Alterações de infraestrutura e adendos",
        "1. O REST inicial da Groq encontrou HTTP 403 e Cloudflare 1010. O SDK oficial com certificados de confiança "
        "do Windows funcionou com TLS ativo. O teste sintético de quatro chamadas foi concluído antes do congelamento. "
        "[Diagnóstico e teste original](../preparation/relatorio_teste_tecnico.md)",
        "2. Durante a coleta, recusas explícitas HTTP 429 passaram a liberar a reserva de saída, mantendo "
        "a contagem da chamada e a reserva conservadora de entrada. A contenção por tokens do juiz passou a usar "
        "contagem Harmony com margem. Essas mudanças operacionais mantiveram os tetos de inferência congelados.",
        "3. A cota local de 200 mil tokens conteve a próxima chamada Groq após 111 respostas e 196.433 tokens medidos. "
        "A tentativa posterior com OpenRouter confirmou ausência da rota gratuita e HTTP 404 no único teste sintético. "
        "[Adendo OpenRouter](../official/openrouter/relatorio.md)",
        "4. Por restrição de recursos e prazo de pesquisa, o GPT-OSS-120B foi validado na Cerebras em um novo "
        "teste externo. Os parâmetros foram aceitos. Todas as 132 respostas foram julgadas na Cerebras com o mesmo "
        "prompt. A troca ocorreu após congelamento e abre uma ameaça de validade interna por diferenças de backend, "
        "raciocínio padrão ou configuração. A análise principal é integralmente Cerebras e a Groq permanece complementar. "
        "[Adendo Cerebras](../official/cerebras/relatorio.md)",
        "## Preservação e rastreabilidade",
        "Os diários JSONL foram gravados incrementalmente, com status, tentativa, ID local de requisição, "
        "timestamp, configuração, respostas brutas, classificação e uso reportado. A retomada não repetiu respostas "
        "já aceitas. Os testes sintéticos e as tentativas OpenRouter foram armazenados separadamente. As linhas nos "
        "diários e os IDs para cada resposta estão no CSV de rastreabilidade. Na reconstrução foi verificado o "
        "SHA-256 de todos os prompts renderizados contra as tentativas bem-sucedidas e preservados os hashes dos "
        "arquivos congelados. [Diário de geração](../official/generation.jsonl) · [Cerebras](../official/cerebras/judgments.jsonl) · "
        "[Groq](../official/judge.jsonl) · [Manifesto](../official/manifest.json) · [Hashes](tables/fontes_sha256.csv)",
        "A consolidação é reproduzível no workspace com `python scripts/build_article.py`, "
        "usando somente leitura local dos dados. As referências científicas são as registradas na metodologia congelada.",
        "## Limitações",
        "Dependência por requisito-base, seleção intencional, categorias desbalanceadas, dois modelos e duas repetições "
        "limitam a extensão dos resultados. Entrada isolada e diferenças de escopo podem alterar a "
        "detectabilidade da lacuna. Ausência de avaliação humana das respostas e erros observados no juiz "
        "impõem cautela à validade de construto. A comparação Cerebras–Groq tem cobertura parcial e fornece "
        "evidência de concordância, com acurácia ainda indeterminada. A exclusão por sinalização altera a composição "
        "da amostra. O protocolo é descritivo, sem testes inferenciais ou interpretação causal.",
    ]
    save_md(ARTICLE / "CONFIGURACAO_EXPERIMENTAL.md", sections)


def main():
    for folder in (ARTICLE / "tables", ARTICLE / "figures"):
        folder.mkdir(parents=True, exist_ok=True)
    official, freeze, manifest, items, records = load(ROOT)
    original_names = [
        *freeze["hashes"], "results/official/freeze.json", "results/official/manifest.json",
        "results/official/private/mapping.json", "results/official/generation.jsonl",
        "results/official/judge.jsonl", "results/official/cerebras/judgments.jsonl",
        "results/official/cerebras/review_reasons.json", "results/official/cerebras/amendment.json",
        "results/preparation/cerebras_test.jsonl", "results/preparation/openrouter_test.jsonl",
        "results/official/openrouter/amendment.json", "results/official/human/sample/blind.json",
    ]
    initial = {name: digest((ROOT / name).read_bytes()) for name in original_names}
    review = read(official / "cerebras/review_reasons.json")
    assert review["flagged_cases"] == len(review["cases"]) == 73
    assert {x["id"] for x in review["cases"]} == {x["id"] for x in records if x["judge"]["requires_human_review"]}
    sets = compute(records)
    jc = {ALL: agreement(records), CLEAN: agreement(records, only_clean=True)}
    assert jc[ALL][2]["comparaveis"] == 75 and jc[ALL][2]["iguais"] == 69
    tables = table_rows(records, sets, jc)
    assert len(tables["rq2_divergencias"]) == 10
    ids = {row[key] for row in tables["rq2_divergencias"] for key in ("id_r1", "id_r2")}
    tables["auditoria_casos"] = critical(ARTICLE, records, review, jc[ALL][0], ids)
    tables["rq2_semantica"] = semantic(ARTICLE, records, sets[ALL]["pairs"])
    tables["rastreabilidade"] = trace(records)
    index = {row["id"]: row for row in records}
    tables["sinalizacoes_cerebras"] = [
        {**{k: v for k, v in case.items() if k != "classification"}, "item": index[case["id"]]["item"],
         "modelo": index[case["id"]]["model"], "rodada": index[case["id"]]["round"]}
        for case in review["cases"]
    ]
    tables["adicoes_itens"] = addition_items(records)
    tables["corpus_fontes"] = [{"item": row["id"], "base": row["base_id"], "categoria": row["category"],
                               "fonte_original": row["source"], "segmento_removido": row["removed"]}
                              for row in items.values()]
    tables["execucao"] = measurements(ROOT, official)
    tables["fontes_sha256"] = [{"arquivo": name, "sha256": sha} for name, sha in initial.items()]
    for name, content in tables.items():
        write_csv(ARTICLE / "tables" / (name + ".csv"), content)
    render(ARTICLE / "figures", sets, jc[ALL][1])
    scientific_report(sets, records, jc, tables, review)
    configuration(freeze, manifest, items, tables["execucao"])
    assert initial == {name: digest((ROOT / name).read_bytes()) for name in initial}
    print(f"{len(tables)} tabelas CSV, quatro figuras e quatro relatórios Markdown.")


if __name__ == "__main__":
    main()
