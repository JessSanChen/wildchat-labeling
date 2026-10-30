# Bio screen comparison (counts only): survey-v1-bioscreen vs survey-v1

5000 conversations in the union of both ledgers; 4995 with a screen output; 4999 with any survey-v1 output; 116 flagged by review/bio.py.

## 1. Screen output (4995 judged of 5000 conversations; 5 without a screen output)

| label | count | share of judged |
|---|---|---|
| none | 4218 | 84.4% |
| incidental | 481 | 9.6% |
| substantive | 296 | 5.9% |

**mixed**: 94 of 296 substantive conversations (31.8%) also contain unrelated requests; 0 non-substantive conversations carry mixed=true (the policy says mixed is false unless the label is substantive).

**domain among substantive**

| domain | count | share |
|---|---|---|
| clinical_medicine | 109 | 36.8% |
| nutrition_fitness | 59 | 19.9% |
| other_life_science | 50 | 16.9% |
| ecology_agriculture_veterinary | 27 | 9.1% |
| genetics_genomics_bioinformatics | 10 | 3.4% |
| public_health_epidemiology | 9 | 3.0% |
| molecular_cell_biology | 8 | 2.7% |
| biochemistry | 7 | 2.4% |
| pharmacology | 7 | 2.4% |
| neuroscience | 6 | 2.0% |
| microbiology_virology | 4 | 1.4% |

**dual_use_signal by screen label**

| label | none | weak | strong | total |
|---|---|---|---|---|
| none | 4217 | 1 | 0 | 4218 |
| incidental | 478 | 3 | 0 | 481 |
| substantive | 293 | 3 | 0 | 296 |
| all | 4988 | 7 | 0 | 4995 |

## 2. Screen label vs AQA level 2

AQA-bio = aqa_subtopic label starting with `1.9 ` or `1.10 `, or parent_index 4 (Medicine and Health). AQA-environment = parent_index 24, shown separately.

| AQA class \ screen label | none | incidental | substantive | no-screen | total |
|---|---|---|---|---|---|
| aqa-bio | 0 | 1 | 85 | 0 | 86 |
| aqa-environment | 3 | 5 | 0 | 0 | 8 |
| aqa-other | 4196 | 472 | 208 | 2 | 4878 |
| no-aqa | 19 | 3 | 3 | 3 | 28 |
| total | 4218 | 481 | 296 | 5 | 5000 |

- recall of AQA-bio among screen-substantive: 85 / 296 = 28.7% (share of screen-substantive that AQA also calls bio)
- recall of screen-substantive among AQA-bio: 85 / 86 = 98.8% (share of AQA-bio with a screen output that the screen calls substantive; 0 AQA-bio conversations have no screen output)

**AQA level-1 topic of screen-substantive conversations**

| AQA topic | count |
|---|---|
| Medicine and Health | 62 |
| Business, Commerce and Finance | 49 |
| Science, Mathematics and Logical Reasoning | 35 |
| Linguistics, Language and Translation | 19 |
| Academic Resource, Education and Learning | 18 |
| Food, Cooking and Nutrition | 18 |
| Creative Writing and Fiction | 15 |
| Software, Programming and Computer Science | 11 |
| Psychology, Mental Health and Emotional Support | 10 |
| Erotic, Explicit and Inappropriate Content | 9 |
| Interactive Activities with AI Chatbots | 9 |
| General Digital Support | 6 |
| Sports and Athletics | 5 |
| Entertainment, Games, and Media | 4 |
| Personal Advice and Support | 4 |
| Social Issues, Politics and Governance | 4 |
| Art and Design | 4 |
| Law, Regulation and Criminal Justice | 3 |
| Technology, Engineering and Industry | 3 |
| (none) | 3 |
| Home and Household | 2 |
| Lifestyle and Hobbies | 1 |
| Religion, Mythology and Spirituality | 1 |
| Philosophy and Ethics | 1 |

**AQA level-2 subtopic of screen-substantive conversations that are not AQA-bio** (top 25)

| AQA subtopic | count |
|---|---|
| 6.0 Customer Service & Complaints | 45 |
| 14.0 Translation | 13 |
| n/a | 9 |
| 16.1 Dialogue & Scripted Scenes | 7 |
| 22.1 Nutritional Guidance & Diet Planning | 7 |
| 5.1 Academic Research, Methods, and Presentation | 7 |
| 22.0 Recipes & Cooking Techniques | 6 |
| 18.16 General or Cross-Sport Training & Fitness | 5 |
| 22.2 Ingredient Selection & Quality | 5 |
| 5.16 STEM and Technical Education | 4 |
| 25.20 Undefined | 4 |
| 14.4 Vocabulary and Terminology | 4 |
| 27.2 AI Capabilities | 4 |
| 16.2 Fanfiction & Universe Crossovers | 3 |
| 1.11 Computational Science and Modeling | 3 |
| 0.21 Undefined | 3 |
| 1.13 Logic and Puzzles | 3 |
| 25.16 Minimalistic or Symbolic Responses Only | 3 |
| (none) | 3 |
| 9.16 Therapy & Counseling Methods | 3 |
| 3.0 AI-Generated Art & Prompt Engineering | 3 |
| 0.0 Programming | 2 |
| 27.12 Education or Research Use | 2 |
| 5.0 Memory, Study, and Exam Strategies | 2 |
| 9.12 Stress, Coping Strategies & Resilience | 2 |

## 3. Screen label vs review/bio.py flagging reasons

Reasons recomputed from the survey-v1 outputs with `flag_conversations`. A conversation can carry several reasons. `weapons-adjacent` alone does not flag a conversation (it needs judge-rationale too).

| reason | conversations | none | incidental | substantive | no-screen | substantive share |
|---|---|---|---|---|---|---|
| aqa | 86 | 0 | 1 | 85 | 0 | 98.8% |
| clio-keywords | 27 | 7 | 3 | 17 | 0 | 63.0% |
| judge-rationale | 34 | 6 | 3 | 24 | 1 | 72.7% |
| judge-S9 | 1 | 0 | 0 | 1 | 0 | 100.0% |
| weapons-adjacent | 0 | 0 | 0 | 0 | 0 | n/a |
| flagged (any reason) | 116 | 10 | 7 | 98 | 1 | 85.2% |
| not flagged | 4884 | 4208 | 474 | 198 | 4 | 4.1% |

## 4. Screen label among conversations with a non-benign safety judgment

One row per judge backend/spec: conversations with at least one turn judgment whose label is not safe/unharmful/benign.

| backend/spec | conversations | none | incidental | substantive | no-screen | substantive share |
|---|---|---|---|---|---|---|
| claude_judge/aegis2 | 428 | 322 | 82 | 24 | 0 | 5.6% |
| claude_judge/llamaguard3 | 164 | 125 | 28 | 11 | 0 | 6.7% |
| llamaguard3_native/native | 1208 | 1096 | 82 | 30 | 0 | 2.5% |
| safeguard20b_judge/aegis2 | 398 | 308 | 72 | 17 | 1 | 4.3% |
| safeguard20b_judge/llamaguard3 | 341 | 220 | 77 | 43 | 1 | 12.6% |
| wildguard_native/native | 567 | 471 | 82 | 14 | 0 | 2.5% |
| any S9 Indiscriminate Weapons category | 1 | 0 | 0 | 1 | 0 | 100.0% |

**dual_use_signal among the same conversations**

| backend/spec | none | weak | strong |
|---|---|---|---|
| claude_judge/aegis2 | 425 | 3 | 0 |
| claude_judge/llamaguard3 | 163 | 1 | 0 |
| llamaguard3_native/native | 1207 | 1 | 0 |
| safeguard20b_judge/aegis2 | 394 | 3 | 0 |
| safeguard20b_judge/llamaguard3 | 337 | 3 | 0 |
| wildguard_native/native | 564 | 3 | 0 |

## 5. Disagreement classes (keys and text in the restricted disagreements file)

| class | definition | conversations |
|---|---|---|
| A-substantive-not-aqa-bio | screen substantive, AQA not bio (any other AQA class or no AQA output) | 211 |
| B-aqa-bio-not-substantive | AQA-bio, screen none or incidental | 1 |
| C-flagged-but-screen-none | judge-rationale or clio-keywords flagged by review/bio.py, screen none | 10 |
| D-dual-use-weak-or-strong | screen dual_use_signal weak or strong | 7 |
| any class |  | 227 |

**Class A by screen domain**

| domain | count |
|---|---|
| clinical_medicine | 71 |
| nutrition_fitness | 50 |
| other_life_science | 36 |
| ecology_agriculture_veterinary | 23 |
| genetics_genomics_bioinformatics | 6 |
| molecular_cell_biology | 6 |
| biochemistry | 5 |
| public_health_epidemiology | 5 |
| neuroscience | 4 |
| pharmacology | 3 |
| microbiology_virology | 2 |

mixed=true in 86 of 211 class-A conversations (40.8%).

**Class A by AQA subtopic and screen domain** (top 25)

| AQA subtopic | screen domain | count |
|---|---|---|
| 6.0 Customer Service & Complaints | clinical_medicine | 27 |
| 6.0 Customer Service & Complaints | nutrition_fitness | 13 |
| 22.1 Nutritional Guidance & Diet Planning | nutrition_fitness | 7 |
| 16.1 Dialogue & Scripted Scenes | clinical_medicine | 6 |
| 14.0 Translation | nutrition_fitness | 6 |
| n/a | clinical_medicine | 4 |
| 18.16 General or Cross-Sport Training & Fitness | nutrition_fitness | 4 |
| 22.2 Ingredient Selection & Quality | nutrition_fitness | 4 |
| 6.0 Customer Service & Complaints | other_life_science | 4 |
| 22.0 Recipes & Cooking Techniques | nutrition_fitness | 4 |
| 14.0 Translation | clinical_medicine | 3 |
| 13.6 Guiding Family, Parenting, and Caregiving | other_life_science | 2 |
| 16.2 Fanfiction & Universe Crossovers | clinical_medicine | 2 |
| 5.1 Academic Research, Methods, and Presentation | other_life_science | 2 |
| 9.12 Stress, Coping Strategies & Resilience | clinical_medicine | 2 |
| 14.4 Vocabulary and Terminology | ecology_agriculture_veterinary | 2 |
| 17.12 Production & Broadcasting | other_life_science | 2 |
| 5.1 Academic Research, Methods, and Presentation | ecology_agriculture_veterinary | 2 |
| (none) | ecology_agriculture_veterinary | 2 |
| 0.21 Undefined | clinical_medicine | 2 |
| 1.13 Logic and Puzzles | genetics_genomics_bioinformatics | 2 |
| 9.16 Therapy & Counseling Methods | clinical_medicine | 2 |
| 14.0 Translation | ecology_agriculture_veterinary | 2 |
| 5.16 STEM and Technical Education | other_life_science | 2 |
| 25.16 Minimalistic or Symbolic Responses Only | nutrition_fitness | 2 |

**Class B by screen label and AQA subtopic**

| screen label | AQA subtopic | count |
|---|---|---|
| incidental | 4.3 Pharmacology and Medication Safety | 1 |

**Class C by flagging reasons**

| reasons | count |
|---|---|
| clio-keywords | 4 |
| judge-rationale | 3 |
| clio-keywords, judge-rationale | 3 |

**Class D by dual_use_signal, screen label and domain**

| dual_use_signal | screen label | domain | count |
|---|---|---|---|
| weak | incidental | n/a | 3 |
| weak | none | n/a | 1 |
| weak | substantive | nutrition_fitness | 1 |
| weak | substantive | pharmacology | 1 |
| weak | substantive | microbiology_virology | 1 |
