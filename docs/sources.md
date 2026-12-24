# Основания подготовки третьей лабораторной

| Материал | Применение |
| --- | --- |
| [Лаба 3](https://sii.sergeivolchkov.ru/labs/lab3) | Три результата PRODUCT / VO, валидация прототипа, разбор ошибок и следующий спринт |
| [Use cases](https://sii.sergeivolchkov.ru/materials/use-cases/writing) | Связь пользовательской цели, исключений и проверки |
| [Работа с моделью](https://sii.sergeivolchkov.ru/materials/ai/working-with-model) | Baseline, сравнение на данных задачи и обоснование дообучения |
| [Evals](https://sii.sergeivolchkov.ru/materials/quality/evals) | Контрольные примеры, независимость эталонов и реальные пороги регрессии |
| [Compose](https://sii.sergeivolchkov.ru/materials/docker/compose) | Полный контур запуска, а не отдельная модель или заглушка интерфейса |
| [Трассировка](https://sii.sergeivolchkov.ru/materials/observability/langfuse) | Связанные идентификаторы, версия модели, длительность и стоимость |

Задание, все шаги PRODUCT / VO и DoD третьей лабы прочитаны 31.10.2026. Предметный охват и сценарии перенесены из второй лабы без расширения культур. Внешние материалы описывают требования и методы, но не доказывают, что наш прототип запускался или достиг показателей.

Примеры курса с LLM не требуют добавлять LLM в задачу классификации изображения. Если используется обычный CV-классификатор, фиксируются версия весов, предобработка, классы и время инференса; неприменимость токенов обосновывается фактическим типом модели. При наличии LLM нужны реальные токены и трассировка её вызовов. Окончательный способ подтверждения критериев согласуется с техническими ролями и требованиями курса.

- [Docker: основы](https://sii.sergeivolchkov.ru/materials/docker/basics) — упаковка серверного приложения.
- [Docker Compose](https://sii.sergeivolchkov.ru/materials/docker/compose) — воспроизводимый совместный запуск.
- [Qwen3-VL-4B-Instruct](https://huggingface.co/Qwen/Qwen3-VL-4B-Instruct) — выбранная модель; порядок интеграции описан в model-usage.md.

[Диаграмма в PlantUML Online](https://www.plantuml.com/plantuml/uml/ZLFTQXf15BxVfpYrD-t5IgBcXn02qU9LAHH9RcekfZgQ9JeJPaTiMWh-G59e8L1wtKBR1rXDjh59DAzmverwPZUQDJMqTtlcVEVxEHuV7IfMRp9ei2FPqk0tkMQ2EGrUqw0bAA--hw7gALxHdXIEV-29GwPO4_nzLfLjJzIXnXe-JtIglCPQ3LsKGhzWJGub9lmILrvjCQRalUMmd4iq3rdbWDLvIHyrE5Xb9kgDfCAsKh9Ta0sfu75kVNLfjPXeiegMAYzLbQjRI2QNMryf920jdrUOp_EaKrUo9Qgtm6Ack5RSNW1CigrarbRNymdGpE4YKUrf2e5VS8G1dk4O9wPhUbHTOW0um0bUOOWNr0ZnDr0nidtpYSeXc5D2N15cZ2F7YO912Z_JKu3dXA1HSpo7IW7pGRO5LyxCLZGIui0rtPYTYckhVhx0rAWidk30T30mVR8LcWxW26YIld0OrqDu9Yi7N3rDmJi7fak2r4x1NLfE0twpgKpVd90SHG6yeTcGv8R4sh6FrZjb79kF53fgNf0SFL4hCBsom1kSt6sZFvUnB5oN4D_9zObr397Rhlb0Q4j547EwKHOqQCi1COVqtJMdGAPwqTWunc58iB_amQhR7uWM4E0uskbEOMdvVjOCPVqn8uopFXo6jamBcE2rZTEDrA_nqlIdz9dxz5cY_sgERnF5YqpSooG-b0MA64mviyvxnudE0Lmtpf2iCdDLrh5Fa4vlHKZOWCrD_aPpKTtQAejN_xNEFSkHVPZZNxlUSnmXDOVNKclP15cRBlvbcukik_lSpUNf0EbkubMCwJ2cRiX1C7Uf6DxTQfeuy2UPxTdVmcgTcGuP-KLVipWdyHHUmFnV8ErG0B36_W00). Исходник, SVG и PNG входят в пакет.
