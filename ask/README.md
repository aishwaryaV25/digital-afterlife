# Ask your archive

Can a small language model turn "photos of Goa that Ravi shared last year" into an exact search? This measures it, before
anything is trained, and then again after training. The vault uses the result: its search box also takes questions.
[How to turn the model on](../docs/operations.md#questions-in-plain-words).

The model only fills in a form (words, kind of file, person, first and last day). It cannot open, change, share or delete
anything. It runs on this computer, and the archive and the people in the questions are made up.

## What was found

100 test questions, on a laptop without a graphics card, 2026-12-28 and 29. "Right" means that a question finds exactly the
right files, no more and no fewer. The range is where the true share probably is (95 %).

| Who answers | Right | Range | Time for a question |
| --- | --- | --- | --- |
| Today's search, given the whole question | 4 | 2 to 10 % | none to speak of |
| Fixed rules, no AI | 58 | 48 to 67 % | none to speak of |
| Fixed rules that also correct spelling | 65 | 55 to 74 % | none to speak of |
| `qwen2.5:3b`, not trained, with instructions and 8 examples | 38 | 29 to 48 % | 7 s |
| Rules, and the model for the 33 questions they are unsure of | **71** | 61 to 79 % | 7 s for those 33 |

- **The untrained model alone is worse than fixed rules.** Of the questions that only one of the two got right, 33 went to the
  rules and 6 to the model.
- **The rules know when they do not know.** Where they were sure, 65 of 67 were right. So only a third needs a model.
- **Other languages are the gap.** The rules got 0 of 12, and the model 1 of 12.
- **The model often understands and then says it twice:** by Priya, and also the word "Priya". Dropping such repeats would give
  61 alone and 81 after the rules. This was noticed in the test answers, so it is a hint and not a
  result. It has to be measured again with new questions.

## After training

Trained on 2026-12-29 on Google Colab's free T4 graphics card with [`colab.ipynb`](colab.ipynb), from made-up questions only.
The 100 questions in [`final.txt`](questions/final.txt) were written and locked before, with other people, subjects and days.

| Who answers the locked questions | Right | Range |
| --- | --- | --- |
| Today's search, given the whole question | 5 | 2 to 11 % |
| Fixed rules that also correct spelling | 49 | 39 to 59 % |
| `Qwen2.5-1.5B`, not trained, repeated words dropped | 48 | 38 to 58 % |
| Rules, and the untrained model where they are unsure | 67 | |
| `Qwen2.5-1.5B` after SFT on 8000 examples | **90** | 83 to 94 % |
| The same after 200 steps of RFT | **90** | 83 to 94 % |
| The last one in Ollama, with 8-bit numbers, on a laptop without a graphics card | **92** | 85 to 96 % |

- **SFT did it.** It took 20 minutes. Questions in other languages went from 6 to 19 of 23.
- **RFT added nothing that can be shown.** It took 42 minutes. Its score in practice rose from 0.55 to 0.78, and on the
  older 100 questions it has 92 instead of 89, which is within chance. After SFT, 1907 of 2000 new made-up questions
  were right already, so there was little left to learn from.
- **The rules are no longer needed.** With them it is 88 after SFT and 89 after RFT.
- **What this does not show.** Claude wrote the examples and the questions, so both may share its habits. Nobody who speaks
  the languages every day has checked them. Questions from real people may do worse.
- **On a laptop it is as good.** 92 instead of 90 is chance, or the fixed form that Ollama makes it keep to. An answer takes
  4.1 s (median, i5-1135G7), 95 of 100 at most 6.1 s. It needs 1.8 GB of memory and a file of 1.6 GB.
  [`join.py`](join.py) makes that file.
- **How it goes wrong.** It put Lisbon into London, left out "Momo" and took January 2026 for January 2027. So the app has to
  show what was searched for, and let people change it.
- **In the vault** the model gets the same words as here, and the rules are the same too. A test in
  [`test_asking.py`](../server/tests/test_asking.py) compares them for every question. New there are full names, which become first names before the
  model sees them. That part has tests, but no measurement of its own.
- **Not tried yet:** the models of Groq and Gemini, for which [`hosted.py`](hosted.py) is ready.

## How far to trust this

- Claude wrote the questions, the rules and the instructions. Real people ask differently, and nobody was asked.
- Rules and instructions were written with 38 practice questions, about other people, files and days. They were fixed before
  the test questions were run, once.
- A hundred questions are few. Between 65 and 71 there may be no real difference.
- Each question has files that are wrong in one respect only, so half an answer does not pass.
- One model was tried, a small one. Its memory was limited to 1536 tokens, which its instructions and answers fit into.

## Run it

```sh
python measure.py test rules-spelling
python measure.py test qwen2.5:3b --examples                 # needs Ollama
python measure.py test qwen2.5:3b --examples --rules-first
python -m pytest
```

Every answer is in `results/`. Delete a file there to ask the model again. `practice-…-first-try.json` was made with an earlier
version of the instructions (18 of 38, and 17 with the present ones).
