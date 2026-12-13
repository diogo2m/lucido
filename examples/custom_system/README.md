# custom_system — sistema autoral mínimo

Exemplo usado pelo [tutorial](../../docs/tutorial.pt-BR.md). Ele não importa
`simulation/` nem o pacote de exemplos: é um sistema independente.

```bash
pip install -e . -e ./examples/custom_system
lucido plugins | grep task_placement
lucido run --config examples/custom_system/config.json --provider fake
lucido validate examples/custom_system/runs
```

Contrato implementado:

- `TaskScenario`: `reset`, `entities`, `view`, `action_schema`, `parse`, `check`,
  `apply`, `intent_scorer`.
- `check` só aplica invariantes duros (capacidade). Latência é o `IntentScore`.
- `parse` levanta `ParseError` quando o JSON não bate com o schema.
- As heurísticas devolvem `Action` e não mutam o estado.
