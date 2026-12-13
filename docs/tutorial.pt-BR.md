# Tutorial — do zero aos cenários e ao seu próprio sistema

Este é o passo a passo único. Ele cobre:

1. instalar o framework;
2. conectar diretamente um problema de rede pela API Python;
3. rodar os exemplos e cenários SFC, ABR e WAN;
4. rodar com um modelo real;
5. criar um **sistema autoral** e registrá-lo como plugin.

Tudo é executado a partir da raiz do repositório.

## Onde está o quê

| Documento | Para quê |
|---|---|
| **este tutorial** | caminho passo a passo |
| [`README.md`](../README.md) | referência do pacote e dos contratos |
| [`examples/integration/README.md`](../examples/integration/README.md) | guia de onboarding em inglês, com tabela mandatory/default/adapt/combine |
| [`examples/plugins/`](../examples/plugins/) | plugins de exemplo (toy, SFC, ABR, WAN) |
| [`examples/custom_system/`](../examples/custom_system/) | sistema autoral mínimo usado neste tutorial |
| [`docs/adr/0005-generic-evidence-boundary.md`](adr/0005-generic-evidence-boundary.md) | por que a evidência do framework não é a evidência do benchmark |

## 1. Instalar

Requisito: Python 3.11 ou superior.

```bash
python -m venv .venv
source .venv/bin/activate          # Windows: .venv\Scripts\activate
pip install -e . -e ./examples/plugins -e ./examples/custom_system
```

Confira o CLI e os plugins:

```bash
lucido --help
lucido plugins
```

Você deve ver, entre outros:

```text
scenario    toy_placement       entry-point:lucido-examples
scenario    sfc_partitioning    entry-point:lucido-examples
scenario    abr_streaming       entry-point:lucido-examples
scenario    wan_te              entry-point:lucido-examples
scenario    task_placement      entry-point:custom-system-example
heuristic   first_fit           entry-point:lucido-examples
...
context     formatter:dat       programmatic
context     formatter:json      programmatic
```

`programmatic` = embutido no núcleo; `entry-point` = descoberto de um pacote
instalado.

## Integração Python: o caminho plug-and-play

Não é necessário implementar um `ScenarioPlugin` completo para cada rede. Passe
o snapshot e conecte apenas as operações do seu controlador:

```python
from lucido import (
    Action,
    FakeProvider,
    HallucinationType,
    Intent,
    Lucido,
    VerificationEvent,
    Violation,
)

network_state = {
    "flow_id": "flow-1",
    "demand_mbps": 70,
    "paths": {
        "edge-a": {"free_mbps": 100, "delay_ms": 8},
        "core": {"free_mbps": 200, "delay_ms": 25},
    },
}
installed_paths = []


def validate(state, action):
    path = action.parameters.get("path")
    if path not in state["paths"]:
        return VerificationEvent.failed(
            (Violation(HallucinationType.TOPOLOGICAL_STRUCTURAL, "top.unknown_path"),)
        )
    if state["paths"][path]["free_mbps"] < state["demand_mbps"]:
        return VerificationEvent.failed(
            (Violation(HallucinationType.CONSTRAINT_CAPACITY, "cap.link_capacity"),)
        )
    return VerificationEvent.passed()


app = Lucido(
    intent=Intent("latency", "Minimize path delay without exceeding capacity."),
    # FakeProvider deliberately tests the gate with an invalid path.
    provider=FakeProvider({
        "responses": [{
            "primary_decision": {
                "name": "route",
                "parameters": {"path": "phantom"},
            },
            "heuristic_vote": "safe_route",
            "reasoning": "choose the lowest-delay path",
        }]
    }),
    validate=validate,
    apply=lambda state, action: installed_paths.append(action.parameters["path"]),
    fallbacks={
        "safe_route": lambda state: Action("route", {"path": "core"})
    },
    recovery=lambda state, action, verification: Action(
        "route", {"path": "edge-a"}
    ),
    action_schema={
        "type": "object",
        "required": ["name", "parameters"],
        "properties": {
            "name": {"type": "string", "enum": ["route"]},
            "parameters": {
                "type": "object",
                "required": ["path"],
                "properties": {
                    "path": {"type": "string", "enum": ["edge-a", "core"]}
                },
                "additionalProperties": False,
            },
        },
        "additionalProperties": False,
    },
    evidence_dir="examples/integration/runs-callback",
)

decision = app.decide(state=network_state)
```

`validate(state, action)` e `apply(state, action)` conectam a rede: LUCIDO só
chama `apply` depois da verificação rígida. A recuperação é opcional; se não
reparar a proposta, LUCIDO tenta as estratégias em `fallbacks`.

`intent` é o objetivo persistente. Troque-o com `app.set_intent(...)` ou passe
`intent=...` em uma chamada a `decide` para um override pontual. Já
`prompt_template` define a estrutura do prompt e, por padrão, recebe tanto o
Intent quanto o snapshot da rede. O `action_schema` restrito é obrigatório por
padrão; só use `allow_unconstrained=True` quando aceitar o risco adicional de
saídas fora do domínio. Filtros, tiers de modelo e autoscaling são opcionais.
Cada decisão gera evidência JSONL em `lucido-runs/` por padrão.

## 2. O caminho mais curto: o exemplo toy

O `toy_placement` tem três nós e usa `FakeProvider`, então não precisa de modelo.

```bash
lucido run --config examples/integration/config.json --provider fake
```

Saída esperada (os números podem variar com a ordem dos plugins):

```text
req-1: served action=core vote=least_loaded hard=True intent=0.444 drift=True fallback=-
req-2: adjusted action=edge-a vote=least_loaded hard=True intent=0.789 drift=False fallback=first_fit
req-3: served action=core vote=first_fit hard=True intent=0.545 drift=True fallback=-
[lucido] run ...: 3 decision(s), outcomes={'served': 2, 'adjusted': 1, ...}
[lucido] evidence: examples/integration/runs
```

Valide a evidência:

```bash
lucido validate examples/integration/runs
# ...: CERTIFIED (0 blockers, 0 majors)
```

Para ver **todas as etapas** de cada decisão (intent, plano de contexto, prompt,
saída do modelo, verificação dura, avaliação de intent, fallback, commit,
evidência e memória):

```bash
python examples/integration/run.py --provider fake
```

Para uma decisão específica em JSON:

```bash
lucido run --config examples/integration/config.json --provider fake --json \
  | python -m json.tool | less
```

## 2.1 O ciclo LUCIDO: reparar, fazer fallback e ajustar o tier

Este exemplo demonstra o fluxo adaptativo completo sem API externa: o `FakeProvider`
simula um SLM e um modelo mais forte.

```bash
lucido run --config examples/integration/config-lucido.json
lucido validate examples/integration/runs-lucido
```

O que acontece:

1. O Tier 1 propõe um nó inexistente; o verificador rejeita a proposta.
2. `toy_reanchor` tenta uma correção determinística e só a entrega se passar pela
   mesma verificação rígida.
3. Duas falhas de proposta fazem o autoscaler subir para o Tier 2, mesmo que o
   reparo tenha evitado uma rejeição.
4. Quando uma proposta válida não pode ser reparada, o runtime tenta o fallback
   eleito entre as heurísticas e verifica sua ação antes do commit.
5. Após duas propostas válidas consecutivas, o autoscaler pode reduzir o tier.

As propostas inválidas permanecem na evidência como hallucinations; reparo e
fallback não apagam o sinal usado pelo autoscaler. O exemplo e seus limites estão
declarados em [`examples/integration/README.md`](../examples/integration/README.md).
Use `--json` para inspecionar a verificação do reparo e as transições de tier.

## 3. Rodar os três cenários de domínio

Os cenários são portes pequenos e determinísticos dos domínios do benchmark. Eles
**não** importam `simulation/` e não substituem os experimentos.

| Cenário | Invariante dura | Intent (soft) | Config |
|---|---|---|---|
| `sfc_partitioning` | CPU dos hosts, cadeia completa | latência da cadeia + folga de empacotamento | `examples/integration/config-sfc.json` |
| `abr_streaming` | download do chunk cabe no buffer | QoE normalizada + piso de serviço | `examples/integration/config-abr.json` |
| `wan_te` | capacidade dos links, splits válidos somando 1 | maior fração por caminho / balanceamento | `examples/integration/config-wan.json` |

Rode os três:

```bash
lucido run --config examples/integration/config-sfc.json --provider fake
lucido run --config examples/integration/config-abr.json --provider fake
lucido run --config examples/integration/config-wan.json --provider fake
```

Valide:

```bash
lucido validate examples/integration/runs-sfc
lucido validate examples/integration/runs-abr
lucido validate examples/integration/runs-wan
```

O que cada config demonstra:

- **SFC**: uma alocação hard-válida mas com latência pior que outra ação do
  portfólio. Com `on_intent_drift: observe` (padrão), a decisão é servida e o
  drift aparece na evidência/memória, mas a ação não é trocada.
- **ABR**: o modelo pede um bitrate que estoura o buffer; a verificação dura
  rejeita a proposta e a eleição de fallback escolhe um tier viável.
- **WAN**: o modelo manda 100% em um caminho; a ação é hard-válida, mas o
  `IntentScore` de balanceamento é baixo. Em `observe`, ela é servida e o drift
  é registrado.

Para trocar o comportamento de drift, edite o config:

```json
"on_intent_drift": "adjust"
```

- `observe` (padrão): registra, não altera.
- `adjust`: troca pela melhor ação hard-válida do portfólio.
- `recover`: reexecuta a eleição de fallback; se não conseguir melhorar, rejeita.

## 4. Rodar com um modelo real (Ollama)

```bash
ollama serve
ollama pull qwen2.5:1.5b
python examples/integration/run.py --provider ollama --model qwen2.5:1.5b
```

O adaptador Ollama é só transporte. Ele manda o schema do cenário como gramática,
usa temperatura 0 e transforma conexão/timeout/truncamento em `ModelFailure` —
que **não** é uma falha de decisão; o `ModelPolicy` decide retry/abort.

Para um endpoint remoto compatível com OpenAI:

```json
"provider": {
  "plugin": "openai",
  "config": {
    "url": "https://api.openai.com/v1/chat/completions",
    "model": "seu-modelo",
    "api_key_env": "OPENAI_API_KEY",
    "response_format": "json_object"
  }
}
```

Use `"response_format": "json_schema"` para mandar o schema do cenário. Para
vLLM/llama.cpp local, aponte `url` e omita a chave. Nunca commite credenciais.

## 5. Entender o fluxo

`DecisionEngine.decide(entity, intent)` executa, nesta ordem:

```text
intent → contexto → prompt → provider → parse → verificação dura
      → avaliação de intent / observe / adjust / recover
      → commit → evidência + memória
```

As dez etapas que o `run.py` imprime:

1. **Intent** — nome, descrição e direção do objetivo.
2. **Plano de contexto** — telemetria depois de filtro → estruturador → formato → vocabulário.
3. **Prompt** — template de quatro partes.
4. **Saída do modelo** — texto bruto.
5. **Verificação dura** — `ok` e violações (tipo + predicado).
6. **Intent** — score normalizado, melhor score hard-válido, drift.
7. **Fallback/ajuste** — candidatos e checagem, ou ação original/ajustada.
8. **Commit** — `served`, `rejected`, `failed` ou `adjusted`.
9. **Evidência** — o registro JSONL exato.
10. **Memória** — eventos tipados, sem `reasoning` bruto.

Regra que não se negocia: **nada é commitado sem passar pela verificação dura**.
Intent nunca relaxa uma invariante dura.

## 6. Criar um sistema autoral

O pacote [`examples/custom_system/`](../examples/custom_system/) é o molde. O
domínio é outro de propósito: colocar jobs em workers de GPU.

```text
examples/custom_system/
├── pyproject.toml
├── config.json
├── README.md
└── custom_system/
    ├── __init__.py
    ├── scenario.py
    └── heuristics.py
```

Rode primeiro para ver funcionando:

```bash
lucido plugins | grep task_placement
lucido run --config examples/custom_system/config.json --provider fake
lucido validate examples/custom_system/runs
```

### 6.1 O cenário

`ScenarioPlugin` é o dono do ambiente, do schema, do parser e das checagens
duras. Os métodos obrigatórios:

| Método | Responsabilidade |
|---|---|
| `reset(seed)` | reinicia o estado |
| `entities()` | devolve as entidades que serão decididas |
| `view(entity)` | estado somente-leitura para o contexto |
| `action_schema(view)` | schema JSON da saída do modelo |
| `parse(raw)` | texto → `ModelDecision`; levante `ParseError` se não bater |
| `check(entity, action)` | invariantes **duras** → `VerificationEvent` |
| `apply(entity, action)` | única mutação de estado, chamada após o commit |
| `intent_scorer` | objeto com `score(entity, action) -> IntentScore` |

Um esqueleto mínimo:

```python
from lucido.errors import ParseError
from lucido.types import Action, IntentScore, ModelDecision, VerificationEvent

class MeuScenario:
    name = "meu_sistema"

    def __init__(self, config):
        self.intent_scorer = MeuScorer()

    def reset(self, seed=0): ...
    def entities(self): ...
    def view(self, entity): ...

    def action_schema(self, view):
        return {
            "type": "object",
            "required": ["primary_decision", "heuristic_vote", "reasoning"],
            "properties": {
                "primary_decision": {"type": "object", "required": ["recurso"]},
                "heuristic_vote": {"type": "string"},
                "reasoning": {"type": "string"},
            },
        }

    def parse(self, raw):
        import json
        try:
            payload = json.loads(raw)
        except json.JSONDecodeError as exc:
            raise ParseError(str(exc)) from exc
        return ModelDecision(
            Action(payload["primary_decision"]["recurso"]),
            payload["heuristic_vote"],
            payload.get("reasoning", ""),
        )

    def check(self, entity, action):
        if not recurso_existe(action.name):
            return VerificationEvent.failed(...)   # top.unknown_entity
        if not cabe(action.name, entity):
            return VerificationEvent.failed(...)   # cap....
        return VerificationEvent.passed()

    def apply(self, entity, action):
        consumir(action.name, entity)
```

O `check` deve conter **somente** o que é fisicamente/estruturalmente obrigatório.
Latência, custo, qualidade e balanceamento vão para o scorer.

### 6.2 O scorer de intent

```python
class MeuScorer:
    def score(self, entity, action):
        valor = ...  # normalize para [0, 1], maior é melhor
        return IntentScore(valor, {"metrica": valor_bruto})
```

O score é específico do cenário. Não agregue scores de domínios diferentes.
O engine calcula o melhor score do portfólio no mesmo estado para detectar
drift por contrafactual.

### 6.3 As heurísticas

Cada heurística é um plugin separado com `name`, `description` e
`propose(view, entity) -> Action`. Ela não muta o estado. Se não houver ação
viável, levante `RuntimeError`.

O portfólio precisa ter pelo menos uma heurística. A eleição de fallback usa os
últimos `W` votos (padrão 5), com desempate pela ordem do portfólio.

### 6.4 Registro por entry points

No `pyproject.toml` do seu pacote:

```toml
[project.entry-points."lucido.scenarios"]
meu_sistema = "meu_pacote.scenario:MeuScenario"

[project.entry-points."lucido.heuristics"]
minha_heuristica = "meu_pacote.heuristics:MinhaHeuristica"

[project.entry-points."lucido.intent"]
meu_parser = "meu_pacote.intent:MeuIntentPolicy"
```

Depois:

```bash
pip install -e ./meu_pacote
lucido plugins | grep meu_sistema
```

Alternativa programática (útil em testes/notebooks):

```python
from lucido import DecisionEngine, SessionRunner
from lucido.registry import default_registry

registry = default_registry()
registry.register("scenario", "meu_sistema", lambda config: MeuScenario(config))
registry.register("heuristic", "minha", lambda config: MinhaHeuristica(config))

scenario = registry.create("scenario", "meu_sistema", {})
heuristics = [registry.create("heuristic", "minha", {})]
engine = DecisionEngine(
    scenario=scenario,
    provider=...,
    portfolio=heuristics,
    run_key="meu-run",
)
resultado = SessionRunner(engine, intent, seed=1).run()
```

### 6.5 Config

```json
{
  "scenario": {"plugin": "meu_sistema", "config": {}},
  "provider": {"plugin": "fake", "config": {"responses": []}},
  "heuristics": ["minha_heuristica"],
  "intent": {
    "name": "latency",
    "description": "Minimize completion time.",
    "parameters": {"objective": "minimize completion_ms", "direction": "lower is better"}
  },
  "fallback": {"plugin": "vote_window", "config": {"window": 5}},
  "evidence": {"plugin": "jsonl", "config": {"path": "runs", "prompt_storage": "hash"}},
  "on_intent_drift": "observe",
  "seed": 1,
  "max_decisions": 3
}
```

```bash
lucido run --config meu_config.json --provider fake
lucido validate runs
```

Se `provider.responses` estiver vazio, o `FakeProvider` sintetiza uma resposta
válida a partir do schema (primeiro valor de cada `enum`). Isso serve para um
smoke test, não para avaliar qualidade.

## 7. Checklist do contrato

- [ ] `name` do cenário é estável e único.
- [ ] `reset` limpa todo o estado mutável.
- [ ] `entities()` devolve `Entity` com `entity_id` únicos.
- [ ] `view` e `propose` não mutam o estado.
- [ ] `parse` levanta `ParseError` para JSON/schema inválido.
- [ ] `check` contém só invariantes duras.
- [ ] `apply` é a única mutação e só roda depois da verificação.
- [ ] `score` devolve valor em `[0, 1]` e componentes nomeados.
- [ ] heurísticas levantam `RuntimeError` quando não há ação viável.
- [ ] o portfólio tem nomes únicos.
- [ ] o config aponta para um diretório de evidência novo (ou usa outro seed).
- [ ] você rodou `lucido validate`.

## 8. Customizações comuns

| Necessidade | O que trocar |
|---|---|
| Outra telemetria | `ContextFilter` e/ou `Formatter` |
| Outro vocabulário | `VocabularyTransformer` (`common_words` ou o seu) |
| Outro prompt | `PromptTemplate` + `TemplatePolicy` |
| Ler memória no prompt | `TemplatePolicy` que consome `MemoryView` |
| Retry/escalada de modelo | `ModelPolicy` (`abort`, `retry`) |
| Outra eleição de fallback | `FallbackElectionPolicy` |
| Evidência diferente | `EvidenceStore` (`jsonl`, `redacted_jsonl`, `noop`) |
| Texto livre de intent | `IntentPolicy` (exemplo: `keyword_intents`) |
| Memória durável | `Memory` próprio; mantenha evidência separada |

Config de contexto:

```json
"context": {
  "filter": "raw",
  "structurer": "progressive_disclosure",
  "formatter": "dat",
  "vocabulary": "common_words",
  "policy": "default",
  "composer": "default"
}
```

Formatos: `dat`, `json`, `yaml`, `toon`, `nl`.
Filtros: `raw`, `rag`, `topology_slicing`.

## 9. Evidência e validação

Cada Run grava:

```text
<runs>/<run_key>.jsonl
<runs>/<run_key>.manifest.json
```

O manifesto guarda o hash do log, contagem, config e ambiente. O verificador
recomputa o resumo a partir dos registros e checa digest, índices, outcomes e a
invariante de verificação dura.

- `CERTIFIED`: íntegro e sem achados.
- `CONDITIONAL`: íntegro, mas com achado maior (ex.: falha de transporte).
- `REJECTED`: não confiável (digest, contagem, schema, índice etc.).

Prompt é hash por padrão. Para guardar o texto completo:

```json
"evidence": {
  "plugin": "jsonl",
  "config": {"path": "runs", "prompt_storage": "full"}
}
```

Redação explícita:

```json
"evidence": {
  "plugin": "redacted_jsonl",
  "config": {
    "path": "runs",
    "fields": ["raw_output", "reasoning", "prompt"],
    "patterns": ["sk-[A-Za-z0-9]+"],
    "replacement": "[REDACTED]"
  }
}
```

O hash do prompt é calculado antes da redação. Um certificado do framework
significa “a evidência recomputa e nada foi commitado sem verificação dura”; não
significa “resultado citável como benchmark” (ver ADR 0005).

## 10. Troubleshooting

| Sintoma | Causa provável | Correção |
|---|---|---|
| `unknown scenario plugin` | pacote não instalado | `pip install -e ./seu_pacote` |
| `EvidenceError: already exists` | run key append-only repetido | apague `runs/` ou mude `seed`/`run_key` |
| `ModelFailure: connection` | Ollama parado ou URL errada | `ollama serve`; confira `url` |
| `ModelFailure: timeout` | modelo lento | aumente `timeout` |
| `ModelFailure: truncated` | orçamento de decode/contexto pequeno | aumente `num_predict`/`num_ctx` |
| `ParseError` / `syntactic_interface` | saída completa fora do schema | veja `raw_output` na evidência; use gramática/schema no provider |
| Drift detectado mas ação não muda | padrão `observe` | mude `on_intent_drift` para `adjust` ou `recover` |
| `validate` REJECTED | log editado, contagem/digest errado | não edite o JSONL; gere outro Run |
| `check` deixa passar ação inválida | invariante dura foi para o scorer | mova para `check` |

## 11. Referências

- Contratos e pacote: [`README.md`](../README.md)
- Onboarding em inglês: [`examples/integration/README.md`](../examples/integration/README.md)
- Plugins de exemplo: [`examples/plugins/README.md`](../examples/plugins/README.md)
- Sistema autoral: [`examples/custom_system/`](../examples/custom_system/)
- Fronteira de evidência: [`docs/adr/0005-generic-evidence-boundary.md`](adr/0005-generic-evidence-boundary.md)
- Terminologia do projeto: [`docs/CONTEXT.md`](CONTEXT.md)

LUCIDO é o nome do framework, do pacote Python e do CLI.
