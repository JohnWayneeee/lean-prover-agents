# math-agent-lab

Автономный цикл исследования, формализации, критики, поиска контрпримера и поиска доказательства с проверкой Lean 4 и Mathlib. Статус `proved` или `disproved` возможен только после успешной проверки verifier; Critic — оценка модели, а не формальное доказательство соответствия исходному тексту.

## Установка

Нужны Python 3.11+, Git, elan, Lean и Lake. Версия Lean и Mathlib зафиксированы в `lean/lean-toolchain` и `lean/lake-manifest.json`. В каталоге `lean` выполните `lake exe cache get` и `lake build`. Создайте окружение: `python -m venv .venv`; зависимости Python входят в стандартную библиотеку.

## Запуск

Создайте `tasks/my_task.md` с точной постановкой и задайте `MATH_AGENT_MODEL` и `MATH_AGENT_API_KEY` (либо `OPENAI_API_KEY`). `MATH_AGENT_API_URL` по умолчанию равен `https://api.openai.com/v1` и может указывать на совместимый endpoint, поддерживающий Chat Completions и JSON response format. Затем запустите:

```sh
python -m orchestrator run tasks/my_task.md --max-iters 40 --budget-minutes 120
```

Идентификатор файла должен быть Lean-идентификатором: буквы, цифры и подчёркивания, первая буква латинская. Доступны детерминированные offline-примеры, которые не вызывают модель, но всё равно проверяются Lean:

```sh
python -m orchestrator run tasks/test_001.md --example
python -m orchestrator run tasks/test_002.md --example
python -m orchestrator run tasks/test_003.md --example
```

Каждая попытка сохраняется в `results/attempts.jsonl`, отчёт — в `results/reports/<id>.md`, проверенное доказательство — в `results/proofs/<id>.lean`. Текст фиксированной формализации хранится в `lean/Tasks/<id>/Statement.lean` и `results/formalizations/<id>.lean`, доказательство — в `Proof.lean`. Отдельный файл контрпримера сохраняется в `results/counterexamples/`, проверенные частичные леммы — в `results/partial/`. Ошибки Lean и неудачные стратегии учитываются при последующих запросах. После пяти попыток без подтверждённого прогресса требуется помощь человека. Частичный результат не объявляется доказанным без проверки. Запуски используют общую блокировку `results/locks/workflow.lock`; после аварийного прерывания удалите её вручную, убедившись, что процесс больше не работает.

Проверка Python-логики: `python -m unittest discover -s tests -v`. Эти тесты используют моки и не заменяют реальные прогоны Lean. Проверка готового результата: `python -m scripts.verifier <id> --statement results/formalizations/<id>.lean` использует сохранённый snapshot формализации.

Код модели не исполняется как Python или shell. Lean сам является расширяемым языком с метапрограммированием; ограничительный статический фильтр verifier не заменяет изоляцию ОС. Для недоверенной модели запускайте весь проект в отдельном контейнере или виртуальной машине без доступа к секретам, сети и файлам хоста. Формализацию перед использованием результатов должен проверить математик.
