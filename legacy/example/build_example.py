"""Build the example survey with EDSL and save the three input files."""
import json, random
from edsl import QuestionMultipleChoice, QuestionCheckBox, Survey

rng = random.Random(7)
qs, key = [], {}
for i in range(1, 41):
    name = f"q{i}"
    if i % 8 == 0:
        opts = ["Option 1", "Option 2", "Option 3", "Option 4", "Option 5"]
        qs.append(QuestionCheckBox(question_name=name, question_text=f"Sample select-all question {i}",
                                   question_options=opts, min_selections=1))
        key[name] = sorted(rng.sample(opts, 2))
    elif i % 5 == 0:
        opts = ["True", "False"]
        qs.append(QuestionMultipleChoice(question_name=name, question_text=f"Sample true/false statement {i}",
                                         question_options=opts))
        key[name] = rng.choice(opts)
    else:
        opts = ["First choice", "Second choice", "Third choice", "Fourth choice"]
        qs.append(QuestionMultipleChoice(question_name=name, question_text=f"Sample multiple-choice question {i}",
                                         question_options=opts))
        key[name] = rng.choice(opts)

json.dump(Survey(qs).to_dict(), open("example/survey.json", "w"), indent=1)
json.dump(key, open("example/key.json", "w"), indent=1)
names = ["Amara Okafor", "Ben Castillo", "Chloé Dubois", "Dmitri Volkov", "Elena Rossi", "Farid Haddad",
         "Grace Kim", "Hiro Tanaka", "Imani Brooks", "Jonas Müller", "Kavya Reddy", "Liam O'Connor"]
json.dump([{"id": str(1001 + i), "name": n} for i, n in enumerate(names)],
          open("example/roster.json", "w"), indent=1, ensure_ascii=False)
