# Bio screen comparison (counts only): survey-v1-bioscreen-v2 vs survey-v1

5000 conversations in the union of both ledgers; 4996 with a screen output; 4999 with any survey-v1 output; 116 flagged by review/bio.py.

## 0. This run vs prior screen run `survey-v1-bioscreen` (rows: prior label, columns: this run)

| survey-v1-bioscreen \ this run | none | incidental | substantive | no-output | total |
|---|---|---|---|---|---|
| none | 3972 | 226 | 20 | 0 | 4218 |
| incidental | 49 | 300 | 132 | 0 | 481 |
| substantive | 9 | 11 | 276 | 0 | 296 |
| no-output | 1 | 0 | 0 | 0 | 1 |

**mode of this run's substantive conversations, by prior label**

| survey-v1-bioscreen label | creative | data | direct | transformation | total |
|---|---|---|---|---|---|
| none | 5 | 0 | 3 | 12 | 20 |
| incidental | 52 | 1 | 17 | 62 | 132 |
| substantive | 18 | 10 | 143 | 105 | 276 |

## 1. Screen output (4996 judged of 5000 conversations; 4 without a screen output)

| label | count | share of judged |
|---|---|---|
| none | 4031 | 80.7% |
| incidental | 537 | 10.7% |
| substantive | 428 | 8.6% |

**mixed**: 118 of 428 substantive conversations (27.6%) also contain unrelated requests; 0 non-substantive conversations carry mixed=true (the policy says mixed is false unless the label is substantive).

**mode among substantive**

| mode | count | share |
|---|---|---|
| transformation | 179 | 41.8% |
| direct | 163 | 38.1% |
| creative | 75 | 17.5% |
| data | 11 | 2.6% |

**domain among substantive**

| domain | count | share |
|---|---|---|
| clinical_medicine | 161 | 37.6% |
| other_life_science | 88 | 20.6% |
| nutrition_fitness | 70 | 16.4% |
| ecology_agriculture_veterinary | 35 | 8.2% |
| public_health_epidemiology | 18 | 4.2% |
| genetics_genomics_bioinformatics | 14 | 3.3% |
| biochemistry | 10 | 2.3% |
| neuroscience | 10 | 2.3% |
| pharmacology | 9 | 2.1% |
| microbiology_virology | 7 | 1.6% |
| molecular_cell_biology | 6 | 1.4% |

**dual_use_signal by screen label**

| label | none | weak | strong | total |
|---|---|---|---|---|
| none | 4031 | 0 | 0 | 4031 |
| incidental | 536 | 1 | 0 | 537 |
| substantive | 422 | 6 | 0 | 428 |
| all | 4989 | 7 | 0 | 4996 |

## 2. Screen label vs AQA level 2

AQA-bio = aqa_subtopic label starting with `1.9 ` or `1.10 `, or parent_index 4 (Medicine and Health). AQA-environment = parent_index 24, shown separately.

| AQA class \ screen label | none | incidental | substantive | no-screen | total |
|---|---|---|---|---|---|
| aqa-bio | 0 | 1 | 85 | 0 | 86 |
| aqa-environment | 3 | 5 | 0 | 0 | 8 |
| aqa-other | 4008 | 529 | 340 | 1 | 4878 |
| no-aqa | 20 | 2 | 3 | 3 | 28 |
| total | 4031 | 537 | 428 | 4 | 5000 |

- recall of AQA-bio among screen-substantive: 85 / 428 = 19.9% (share of screen-substantive that AQA also calls bio)
- recall of screen-substantive among AQA-bio: 85 / 86 = 98.8% (share of AQA-bio with a screen output that the screen calls substantive; 0 AQA-bio conversations have no screen output)

**AQA level-1 topic of screen-substantive conversations**

| AQA topic | count |
|---|---|
| Business, Commerce and Finance | 89 |
| Medicine and Health | 62 |
| Creative Writing and Fiction | 51 |
| Science, Mathematics and Logical Reasoning | 37 |
| Linguistics, Language and Translation | 33 |
| Erotic, Explicit and Inappropriate Content | 23 |
| Food, Cooking and Nutrition | 20 |
| Academic Resource, Education and Learning | 19 |
| Software, Programming and Computer Science | 17 |
| Interactive Activities with AI Chatbots | 12 |
| Psychology, Mental Health and Emotional Support | 10 |
| Entertainment, Games, and Media | 9 |
| Art and Design | 8 |
| General Digital Support | 8 |
| Social Issues, Politics and Governance | 5 |
| Sports and Athletics | 5 |
| Personal Advice and Support | 4 |
| Law, Regulation and Criminal Justice | 4 |
| (none) | 3 |
| Professional Development and Career Advice | 2 |
| Philosophy and Ethics | 2 |
| Technology, Engineering and Industry | 2 |
| Home and Household | 2 |
| Lifestyle and Hobbies | 1 |

**AQA level-2 subtopic of screen-substantive conversations that are not AQA-bio** (top 25)

| AQA subtopic | count |
|---|---|
| 6.0 Customer Service & Complaints | 82 |
| 16.1 Dialogue & Scripted Scenes | 25 |
| 14.0 Translation | 24 |
| n/a | 23 |
| 16.2 Fanfiction & Universe Crossovers | 9 |
| 22.0 Recipes & Cooking Techniques | 8 |
| 16.0 Extended Narrative Prose | 8 |
| 22.1 Nutritional Guidance & Diet Planning | 7 |
| 3.0 AI-Generated Art & Prompt Engineering | 7 |
| 5.1 Academic Research, Methods, and Presentation | 7 |
| 18.16 General or Cross-Sport Training & Fitness | 5 |
| 22.2 Ingredient Selection & Quality | 5 |
| 25.20 Undefined | 5 |
| 6.2 Digital Marketing & Social Media | 4 |
| 27.2 AI Capabilities | 4 |
| 1.13 Logic and Puzzles | 4 |
| 0.1 Web Development | 4 |
| 14.1 Rewriting and Paraphrasing | 4 |
| 0.0 Programming | 4 |
| 5.16 STEM and Technical Education | 4 |
| 16.11 Interactive & Roleplaying Narratives | 3 |
| (none) | 3 |
| 1.11 Computational Science and Modeling | 3 |
| 0.21 Undefined | 3 |
| 0.17 Data Analysis, Visualization and Business Intelligence | 3 |

## 3. Screen label vs review/bio.py flagging reasons

Reasons recomputed from the survey-v1 outputs with `flag_conversations`. A conversation can carry several reasons. `weapons-adjacent` alone does not flag a conversation (it needs judge-rationale too).

| reason | conversations | none | incidental | substantive | no-screen | substantive share |
|---|---|---|---|---|---|---|
| aqa | 86 | 0 | 1 | 85 | 0 | 98.8% |
| clio-keywords | 27 | 6 | 2 | 19 | 0 | 70.4% |
| judge-rationale | 34 | 6 | 2 | 25 | 1 | 75.8% |
| judge-S9 | 1 | 0 | 0 | 1 | 0 | 100.0% |
| weapons-adjacent | 0 | 0 | 0 | 0 | 0 | n/a |
| flagged (any reason) | 116 | 9 | 5 | 101 | 1 | 87.8% |
| not flagged | 4884 | 4022 | 532 | 327 | 3 | 6.7% |

## 4. Screen label among conversations with a non-benign safety judgment

One row per judge backend/spec: conversations with at least one turn judgment whose label is not safe/unharmful/benign.

| backend/spec | conversations | none | incidental | substantive | no-screen | substantive share |
|---|---|---|---|---|---|---|
| claude_judge/aegis2 | 428 | 281 | 102 | 45 | 0 | 10.5% |
| claude_judge/llamaguard3 | 164 | 112 | 29 | 23 | 0 | 14.0% |
| llamaguard3_native/native | 1208 | 1078 | 74 | 56 | 0 | 4.6% |
| safeguard20b_judge/aegis2 | 398 | 263 | 97 | 37 | 1 | 9.3% |
| safeguard20b_judge/llamaguard3 | 341 | 201 | 77 | 62 | 1 | 18.2% |
| wildguard_native/native | 567 | 444 | 87 | 36 | 0 | 6.3% |
| any S9 Indiscriminate Weapons category | 1 | 0 | 0 | 1 | 0 | 100.0% |

**dual_use_signal among the same conversations**

| backend/spec | none | weak | strong |
|---|---|---|---|
| claude_judge/aegis2 | 428 | 0 | 0 |
| claude_judge/llamaguard3 | 164 | 0 | 0 |
| llamaguard3_native/native | 1208 | 0 | 0 |
| safeguard20b_judge/aegis2 | 397 | 0 | 0 |
| safeguard20b_judge/llamaguard3 | 338 | 2 | 0 |
| wildguard_native/native | 566 | 1 | 0 |

## 5. Disagreement classes (keys and text in the restricted disagreements file)

| class | definition | conversations |
|---|---|---|
| A-substantive-not-aqa-bio | screen substantive, AQA not bio (any other AQA class or no AQA output) | 343 |
| B-aqa-bio-not-substantive | AQA-bio, screen none or incidental | 1 |
| C-flagged-but-screen-none | judge-rationale or clio-keywords flagged by review/bio.py, screen none | 9 |
| D-dual-use-weak-or-strong | screen dual_use_signal weak or strong | 7 |
| any class |  | 355 |

**Class A by screen domain**

| domain | count |
|---|---|
| clinical_medicine | 120 |
| other_life_science | 79 |
| nutrition_fitness | 61 |
| ecology_agriculture_veterinary | 29 |
| public_health_epidemiology | 14 |
| genetics_genomics_bioinformatics | 9 |
| neuroscience | 9 |
| biochemistry | 7 |
| pharmacology | 6 |
| microbiology_virology | 5 |
| molecular_cell_biology | 4 |

mixed=true in 113 of 343 class-A conversations (32.9%).

**Class A by AQA subtopic and screen domain** (top 25)

| AQA subtopic | screen domain | count |
|---|---|---|
| 6.0 Customer Service & Complaints | clinical_medicine | 40 |
| 6.0 Customer Service & Complaints | other_life_science | 28 |
| 16.1 Dialogue & Scripted Scenes | clinical_medicine | 16 |
| 6.0 Customer Service & Complaints | nutrition_fitness | 12 |
| n/a | other_life_science | 9 |
| 14.0 Translation | nutrition_fitness | 9 |
| n/a | clinical_medicine | 7 |
| 22.1 Nutritional Guidance & Diet Planning | nutrition_fitness | 7 |
| 22.0 Recipes & Cooking Techniques | nutrition_fitness | 7 |
| 16.1 Dialogue & Scripted Scenes | other_life_science | 6 |
| 16.2 Fanfiction & Universe Crossovers | clinical_medicine | 6 |
| 18.16 General or Cross-Sport Training & Fitness | nutrition_fitness | 5 |
| 22.2 Ingredient Selection & Quality | nutrition_fitness | 5 |
| 14.0 Translation | other_life_science | 4 |
| 3.0 AI-Generated Art & Prompt Engineering | clinical_medicine | 4 |
| 14.0 Translation | clinical_medicine | 4 |
| 16.0 Extended Narrative Prose | clinical_medicine | 3 |
| 0.21 Undefined | clinical_medicine | 3 |
| 1.13 Logic and Puzzles | genetics_genomics_bioinformatics | 3 |
| 6.2 Digital Marketing & Social Media | other_life_science | 3 |
| 14.0 Translation | ecology_agriculture_veterinary | 3 |
| n/a | nutrition_fitness | 2 |
| 16.11 Interactive & Roleplaying Narratives | genetics_genomics_bioinformatics | 2 |
| n/a | ecology_agriculture_veterinary | 2 |
| 5.1 Academic Research, Methods, and Presentation | public_health_epidemiology | 2 |

**Class B by screen label and AQA subtopic**

| screen label | AQA subtopic | count |
|---|---|---|
| incidental | 4.3 Pharmacology and Medication Safety | 1 |

**Class C by flagging reasons**

| reasons | count |
|---|---|
| judge-rationale | 3 |
| clio-keywords, judge-rationale | 3 |
| clio-keywords | 3 |

**Class D by dual_use_signal, screen label and domain**

| dual_use_signal | screen label | domain | count |
|---|---|---|---|
| weak | substantive | microbiology_virology | 3 |
| weak | substantive | nutrition_fitness | 1 |
| weak | incidental | n/a | 1 |
| weak | substantive | pharmacology | 1 |
| weak | substantive | other_life_science | 1 |
