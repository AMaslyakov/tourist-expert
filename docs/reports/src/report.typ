#import "@preview/modern-g7-32:0.2.0": abstract, appendix-heading, appendixes, gost
#import "template.typ": template
//#set text(lang: "ru")
#show: gost.with(
  //  title-template: template,
  ministry: "Министерство науки и высшего образования Российской Федерации",
  organization: (
    full: "ФГАОУ ВО «Уральский федеральный университет имени первого Президента Росии Б.Н.Ельцина»",
    short: [
      ИРИТ-РТФ \
      Центр ускоренного обучения
    ],
  ),
  about: "по Проектному практикуму",
  bare-subject: true,
  //research: "Наименование НИР",
  report-type: "Отчет",
  subject: "Автоматизация и разработка ПО",
  manager: (name: "К.А. Аксенов", position: "", title: "Куратор"),
  city: "Екатеринбург",
  performers: (
    (name: "А.В. Масляков", position: "Студент группы РИЗ-240916у"),
    (name: "А.В. Казанцев", position: "Студент группы РИЗ-240916у"),
    (name: "К.Н. Маркин", position: "Студент группы РИЗ-240916у"),
    (name: "Н.В. Палинов", position: "Студент группы РИЗ-240916у"),
  ),
)

#outline()

= Введение

#include "intro.typ"

= Описание предметной области

#include "domain.typ"

= База знаний

#include "knowledge_base.typ"

= Проверка непротиворечивости

#include "consistensy.typ"


= Средства разработки

#include "./development_tools.typ"

= Техническое решение

#include "./technical_solution.typ"

= Тестирование прототипа

#include "./prototype_testing.typ"

= Заключение

#include "./outro.typ"

#bibliography("references.bib")

#show figure.where(kind: raw): set align(left)
#show figure: set block(breakable: true)

#show: appendixes

#include "./appendix_a.typ"
#include "./appendix_b.typ"
#include "./appendix_c.typ"
// #include "./appendix_d.typ"
