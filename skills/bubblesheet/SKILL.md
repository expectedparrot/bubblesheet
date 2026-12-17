---
name: bubblesheet
description: Prepare personalized EDSL exams and team assignments, check version-specific answer keys, grade accepted responses and assemble a weighted gradebook.
---

# BubbleSheet for instructors

Start with the questions, roster, grading policy and assignment title. Use one stable ID per person. Ask for a missing key or propose a rubric for instructor review. Preserve the source survey and work in a new private assignment folder.

1. Use EDSL Survey sampling, required questions, randomization blocks and pinned options for version design. Use an EDSL ScenarioList for individual values and corresponding correct answers. Join by `owner_id`. Inspect values and solutions together. Use `{{ scenario.field }}` references in question text and a separate key. Keep names and solutions out of the rendered question text.
2. Run `bubblesheet prepare --project assignments/midterm --survey survey.ep --roster roster.csv --key key.json --title Midterm --seed 17 --versions 2 --shuffle-options`. For personalized values replace `--versions 2` with `--scenarios variants.ep`. Add `--unique` to require distinct exams. Use `--groups teams.json` for a shared team submission.
3. Inspect each version's proof and the instructor-only `distribution.csv` and `answer-keys.csv`. Check the distinct versions and total sheet count before publishing. All versions share one private survey. Never print proof PDFs for collection.
4. When authorized to publish, run `bubblesheet register --project assignments/midterm`. Default to instructor collection. Use `--mode either` when phone uploads are requested too. Give the instructor the project-level registered.pdf, distribution list and owner upload link. Match both version and printed packet number when handing out copies. Scan all versions together in any order. Names stay on the local distribution list.
5. For collection and scan review, use the EDSL human survey paper skill. The owner can upload each stack under Responses in Coopr. Do not build a second upload survey or read images locally.
6. Run `bubblesheet sync --project assignments/midterm` then `bubblesheet grade --project assignments/midterm`. For local answers skip sync and add `--answers answers.json`. Report missing and pending separately. Show the rubric queue to the instructor and record their decisions as a full JSON map from review reference to points. Grade again with `--marks marks.json`.
7. Verify individual scores in `reports/scores.json`, then use `reports/grades.csv` and `reports/items.csv`. Combine completed assignments with `bubblesheet gradebook assignments/midterm assignments/final --weights 1 2 --output course.csv`. Keep student data and keys private.
