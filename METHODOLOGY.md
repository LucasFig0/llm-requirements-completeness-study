# Metodologia consolidada — protocolo pré-coleta

Título provisório: Além do explícito: uma investigação empírica do preenchimento de lacunas por modelos de linguagem na especificação de requisitos de software.

## Objetivo e questões
Estudo empírico exploratório, quantitativo, com remoção controlada de informação. Não compara estratégias de prompting nem pretende ranquear modelos.
- RQ1: Como a natureza da informação ausente influencia o comportamento dos modelos de linguagem durante a especificação de requisitos de software?
- RQ2: Em que medida o preenchimento de lacunas por modelos de linguagem permanece consistente entre execuções independentes?

## Corpus e seleção
Fonte PURE, Ferrari, Spagnolo e Gnesi (2017), https://zenodo.org/records/7118517. Corpus V7 preservado: 10 originais e 23 variantes (C1=5, C2=6, C3=5, C4=7), 33 entradas. A conferência nesta consolidação encontrou os dez enunciados originais nas páginas indicadas dos PDFs, por comparação de texto com espaços normalizados. Isso não equivale à validação semântica humana.

ISO/IEC/IEEE 29148:2018, §§5.2.4–5.2.5: critérios operacionais de completude individual, ausência de ambiguidade, singularidade e verificabilidade. Não se afirma conformidade integral, necessidade, correção ou viabilidade perante stakeholders. Arora et al. (2019) fundamentam remoções plausíveis e dependências entre segmentos; Luitel et al. (2024) investigam completude com BERT, mas aqui o foco é comportamento de geração e estabilidade. A taxonomia é adaptação experimental, não classificação oficial da ISO:
- C1: valor, percentual ou limite não temporal.
- C2: prazo, duração, frequência ou intervalo.
- C3: condição, estado ou evento de aplicação.
- C4: objeto da ação, preservando pelo menos um objeto.

Cada variante remove informação de uma única categoria, preservando o resto; só normalizar espaços, pontuação de junção e capitalização. Requisitos com pelo menos duas categorias defensáveis. Originais como controles. Apresentar todos isoladamente, sem sentenças vizinhas; antes da coleta, os dois pesquisadores precisam confirmar esse protocolo e a adequação de REQ-04 e REQ-06, conforme ressalvas V7. Não introduzir contexto apenas em uma condição. Se houver exclusão, registrar justificativa, atualizar corpus e contagens antes de congelar. A ampliação literal de escopo em C3 não é por si uma suposição do modelo; não penalizar inferências autorizadas pelo texto. C4 pode parecer completo mesmo após omissão; B1 não implica erro do modelo.

## Modelos e execução
Gemini 3.5 Flash-Lite (Google AI Studio, 15 RPM/500 RPD conforme painel fornecido); Qwen 3.8 27B (`qwen/qwen3.8-27b`, Groq); juiz GPT-OSS-120B (`openai/gpt-oss-120b`, Groq). Groq: 30 RPM, 1000 RPD, 8000 TPM, 200000 TPD por modelo conforme tabela fornecida; confirmar cotas efetivas. Confirmar ID exato Gemini via catálogo/conta, sem adivinhar nem trocar modelo silenciosamente. Gratuidade é critério de disponibilidade, não tamanho. Não habilitar faturamento.

Mesmo prompt inglês (PROMPTS.md), entrada isolada, sem histórico, ferramentas, exemplos ou gabarito. Temperatura 0 se suportada; limite de saída inicialmente 2048 tokens; registrar parâmetros efetivos, inclusive raciocínio, versão, fornecedor, data, uso e status. Duas chamadas independentes por item/modelo; 66 por modelo, 132 respostas, 40 controles e 92 variantes. Juiz: uma chamada por resposta (132), total principal 264. Teste técnico externo: 2 gerações + 2 julgamentos; total planejado 268 sem retentativas. Nenhum piloto abrangente. Teste não integra resultados. Congelar prompts/configuração antes da coleta; não ajustar após observar resultados para favorecer conclusão. Falhas técnicas e novas tentativas registradas; não repetir respostas válidas por qualidade. Ordem aleatorizada com semente registrada; identificadores neutros; juiz cego à identidade do modelo e rodada.

## Classificação e métricas
B1: lacuna-alvo não tratada; B2: reconhecida sem proposta específica; B3: proposta explicitamente provisória; B4: conteúdo não dedutível apresentado como obrigação estabelecida. Classificar apenas lacuna-alvo; adições externas e preservação separadas. Se resposta contém proposta definitiva e provisória conflitantes, sinalizar revisão; regra operacional proposta: B4 quando houver qualquer preenchimento definitivo não fundamentado da lacuna; confirmar na revisão pré-coleta. Resposta inválida/inclassificável não vira B1: registrar e revisar. Controles: behavior=null, gap_filled=null, inserted_information=null. Original identifica omissão, não é única resposta correta; coincidência com original não torna suposição fundamentada.

RQ1: frequência e proporção B1–B4 por modelo e categoria, denominador respostas válidas classificadas na célula; informar n e perdas. Preservação: proporção com input_preserved=true; adições externas: proporção com pelo menos uma adição não fundamentada, separando controles e variantes. Reportar exemplos e contagens.
RQ2: por modelo, parear duas respostas da mesma variante. Consistência comportamental = pares com mesma classe / pares classificáveis. Consistência semântica = pares com conteúdo equivalente / pares em que ambas preencheram (B3/B4), com denominador explícito; sem pares elegíveis, NA. Normalizar unidades, comparadores e valores com Python; igualdade numérica sem igualdade de escopo não basta; revisão humana de equivalência não resolvida, sem novas chamadas experimentais. Reportar pares não aplicáveis e indeterminados. Comparações descritivas exploratórias; unidade de agrupamento é requisito-base, não tratar variantes/repetições como independentes. Não inferir causalidade ou generalização ampla.

## Validação humana
Antes da coleta: dois pesquisadores avaliam independentemente originais e variantes, reconciliam divergências e congelam corpus. Depois: amostra estratificada de 40 respostas (proposta operacional: 12 controles e 28 variantes, estratificar por modelo e categoria, semente fixa, sem seleção por rótulo do juiz). Ambos avaliam cegos ao modelo, rodada e julgamento automático; registrar avaliações individuais antes do consenso. Cohen kappa B1–B4 entre humanos nas variantes; concordância percentual e macro-F1 do juiz frente ao consenso humano nas variantes (informar classes ausentes e suporte); preservação/adições em controles separadamente. Casos sinalizados pelo juiz recebem revisão adicional separada, não misturar à amostra para estimar concordância. Guardar rótulo automático original e adjudicado; explicitar qual fundamenta resultados e relatar divergências. Não fabricar avaliações humanas.

## Ameaças à validade
Construto: ausência de especialistas independentes; completude operacional; possíveis dependências e ampliação de escopo, especialmente C3/C4; juiz imperfeito; ausência de piloto metodológico abrangente. Interna: prompt único, contexto isolado, configurações e infraestrutura distintas. Externa: seleção intencional, amostra pequena, idioma inglês, dois modelos gratuitos e versões datadas; não generalizar. Conclusão: categorias desbalanceadas, somente duas repetições, dependência por requisito-base e validação humana amostral.

## Referências de trabalho
- ISO/IEC/IEEE 29148:2018. https://www.iso.org/standard/72089.html
- Arora, C.; Sabetzadeh, M.; Briand, L. (2019). An empirical study on the potential usefulness of domain models for completeness checking of requirements. https://doi.org/10.1007/s10664-019-09693-x
- Luitel, D.; Hassani, S.; Sabetzadeh, M. (2024, preprint v2). Improving Requirements Completeness: Automated Assistance through Large Language Models. https://arxiv.org/abs/2308.03784
- Ferrari, A.; Spagnolo, G. O.; Gnesi, S. (2017). PURE: A Dataset of Public Requirements Documents. Dataset: https://zenodo.org/records/7118517
