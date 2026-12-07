= Перенос продукционных правил в YAML <appendix-d>

В листинге показан фрагмент проверки результата переноса. Скрипт повторно читает сформированный YAML-файл и сверяет число правил, условия и значения с исходными метаданными.

#figure(
  raw(read("./code/rule_migration.txt"), lang: "python", block: true),
  caption: [Запись и проверка YAML-экспорта],
) <appendix-rule-migration>
