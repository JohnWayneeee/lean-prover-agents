# Lean Prover Agents

[English](README.md) | Русский

Незаконченный исследовательский прототип, внутри репозитория также `math-agent-lab`. Он запускает цикл исследования, формализации, критики, поиска контрпримеров и доказательства с проверкой в Lean 4 и Mathlib. Статусы `proved` и `disproved` ставятся только после успешной верификации. Оценка критика не является формальным доказательством того, что перевод совпадает с исходной задачей.

Роли вызывают локальный **Codex CLI** через `codex exec`. Точка входа: `python -m orchestrator`. Файлы в `scripts/` — вспомогательная проверка и тонкие обёртки над этим CLI.

## Установка

Нужны Python 3.11+, Git, Codex CLI, elan, Lean и Lake. Codex CLI должен быть уже авторизован. Версии Lean и Mathlib зафиксированы в `lean/lean-toolchain` и `lean/lake-manifest.json`. В каталоге `lean` выполните `lake exe cache get` и `lake build`. Оркестратор использует только стандартную библиотеку Python.

## Запуск

Создайте `tasks/my_task.md` с точной постановкой и выполните:

```sh
python -m orchestrator run tasks/my_task.md --max-iters 40 --budget-minutes 120
```

Офлайн-примеры не вызывают модель, но всё равно требуют проверки Lean:

```sh
python -m orchestrator run tasks/test_001.md --example
python -m orchestrator run tasks/test_002.md --example
python -m orchestrator run tasks/test_003.md --example
```

Тесты: `python -m unittest discover -s tests -v`.

Сгенерированный Python и shell-код не исполняется. Фильтр верификатора не заменяет песочницу ОС. Для недоверенной модели запускайте проект в контейнере или виртуальной машине. Перед тем как опираться на результат, формализацию должен проверить математик.

## Лицензия

MIT. См. [LICENSE](LICENSE).
