"""Trains a small model to fill in the search form. Needs a graphics card, see colab.ipynb.

First SFT: it sees questions with the right form, and learns to write the same. Then RFT (GRPO): it answers new questions
in several ways, a program runs each search and scores what it finds, and answers that find more of the right files
become more likely. Nobody's opinion is needed for that score.

    python train.py measure                 the model as it is
    python train.py sft
    python train.py rft                     goes on from what sft made
"""

# ruff: noqa: E501
from __future__ import annotations

import argparse
import json
import random
import statistics
import time
from functools import lru_cache
from pathlib import Path
from typing import Any

import model as asking
import rules
import torch
from archive import Search, fill
from datasets import Dataset
from examples import Example, make
from measure import judged, range_of, sure, tidied
from peft import LoraConfig, PeftModel
from questions import Question, load
from transformers import AutoModelForCausalLM, AutoTokenizer, set_seed
from trl import GRPOConfig, GRPOTrainer, SFTConfig, SFTTrainer

BASE = "Qwen/Qwen2.5-1.5B-Instruct"  # Apache-2.0. The 3B one may only be used for research.
OUT = Path("trained")
RESULTS = Path("results")
SFT_SEED, RFT_SEED, CHECK_SEED = 1, 2, 3
FULL = torch.cuda.is_available() and torch.cuda.is_bf16_supported(including_emulation=False)
AT_ONCE = 4  # Of a batch. More do not fit on the free graphics card of Colab, which has 15 GB.
HALF = torch.cuda.is_available() and not FULL
DTYPE = torch.bfloat16 if FULL else torch.float16 if HALF else torch.float32
DEVICE = "cuda" if torch.cuda.is_available() else "cpu"


def seen_before(question: str) -> bool:
    """Questions of the sets that things are measured with are never learned from."""
    return question.lower().strip(" ?") in _measured_with()


@lru_cache
def _measured_with() -> frozenset[str]:
    return frozenset(
        q.text.lower().strip(" ?") for which in ("practice", "test", "final") for q in load(which)[2]
    )


def tokenizer(base: str) -> Any:
    made = AutoTokenizer.from_pretrained(base)
    made.pad_token = made.pad_token or made.eos_token
    made.padding_side = "left"
    return made


def loaded(base: str, adapter: Path | None = None, *, learning: bool = False) -> Any:
    made = AutoModelForCausalLM.from_pretrained(base, dtype=DTYPE).to(DEVICE)
    return PeftModel.from_pretrained(made, adapter, is_trainable=learning) if adapter else made


# --- measuring ------------------------------------------------------------------------------------------


def read(text: str) -> Any:
    """The form in an answer. Untrained models like to put it between ``` marks, which is not held against them."""
    try:
        return json.loads(text[text.index("{") : text.rindex("}") + 1])
    except ValueError:
        return None


@torch.inference_mode()
def answers(model: Any, words: Any, asked: list[list[dict[str, str]]], batch: int = 32) -> list[str]:
    model.eval()
    order, said = sorted(range(len(asked)), key=lambda i: len(str(asked[i]))), [""] * len(asked)
    for start in range(0, len(order), batch):
        some = order[start : start + batch]
        texts = [
            words.apply_chat_template(asked[i], tokenize=False, add_generation_prompt=True) for i in some
        ]
        given = words(texts, return_tensors="pt", padding=True, add_special_tokens=False).to(model.device)
        out = model.generate(**given, max_new_tokens=96, do_sample=False, temperature=None, top_p=None, top_k=None,
                             pad_token_id=words.pad_token_id)  # fmt: skip
        for i, text in zip(
            some,
            words.batch_decode(out[:, given.input_ids.shape[1] :], skip_special_tokens=True),
            strict=True,
        ):
            said[i] = text
    return said


def measure(model: Any, words: Any, name: str, which: str, *, trained: bool) -> dict[str, int]:
    """How many questions of a set find exactly the right files: alone, tidied, and only where the rules are unsure."""
    world, files, questions = load(which)
    asked = [
        asking.short_messages(q.text, world) if trained else asking.messages(q.text, world, examples=True)
        for q in questions
    ]
    began = time.perf_counter()
    said = answers(model, words, asked)
    seconds = time.perf_counter() - began
    known, right, groups = (
        rules.known_words(files),
        dict.fromkeys(("alone", "tidied", "after the rules"), 0),
        {},
    )
    kept = {}
    for one, text in zip(questions, said, strict=True):
        form, by_rules = read(text), rules.understand(one.text, world, known)
        both = by_rules if sure(by_rules, world, files, known) else tidied(form)
        verdicts = [judged(some, one, world, files)["right"] for some in (form, tidied(form), both)]
        for way, good in zip(right, verdicts, strict=True):
            right[way] += good
        got = groups.setdefault(one.hard, [0, 0])
        got[0], got[1] = got[0] + verdicts[1], got[1] + 1
        kept[one.text] = {"said": text, "right": verdicts[1]}
    RESULTS.mkdir(exist_ok=True)
    (RESULTS / f"{which}-{name}.json").write_text(
        json.dumps({"right": right, "of": len(questions), "answers": kept}, indent=1, ensure_ascii=False)
        + "\n",
        encoding="utf-8",
    )
    low, high = range_of(right["tidied"], len(questions))
    print(f"\n{name} on {which}: " + ", ".join(f"{way} {n}" for way, n in right.items()) + f" of {len(questions)}"
          f" (tidied: {low:.0%} to {high:.0%}), {seconds:.0f} s for all")  # fmt: skip
    print("   tidied: " + ", ".join(f"{hard} {a}/{b}" for hard, (a, b) in groups.items()), flush=True)
    return right


# --- learning -------------------------------------------------------------------------------------------


def score(example: Example, seed: int, text: str) -> float:
    """1 for exactly the right files. Less than a third for some of them, and nothing for what is not a form.

    What the model wrote is only read as data, and run as a search of made-up files. There is no way to score by
    anything but finding the right ones.
    """
    meant = Search.read(example.form, example.world)
    try:
        form = json.loads(text)
    except ValueError:
        return 0.0
    verdict = judged(form, Question("", example.question, meant), example.world, _files(example, seed))
    return 1.0 if verdict["right"] else 0.3 * verdict["score"]


_archives: dict[int, Any] = {}


def _files(example: Example, seed: int) -> Any:
    if seed not in _archives:
        _archives[seed] = fill(example.world, [Search.read(example.form, example.world)], seed)
    return _archives[seed]


def lora() -> LoraConfig:
    return LoraConfig(
        r=16,
        lora_alpha=32,
        lora_dropout=0.0,
        target_modules=["q_proj", "k_proj", "v_proj", "o_proj", "gate_proj", "up_proj", "down_proj"],
        task_type="CAUSAL_LM",
    )


def sft(base: str, count: int, batch: int) -> Any:
    data = Dataset.from_list([
        {
            "prompt": asking.short_messages(e.question, e.world),
            "completion": [{"role": "assistant", "content": json.dumps(e.form, ensure_ascii=False)}],
        }
        for e in make(count, SFT_SEED, but_not=seen_before)
    ])  # fmt: skip
    trainer = SFTTrainer(
        model=loaded(base),
        processing_class=tokenizer(base),
        train_dataset=data,
        peft_config=lora(),
        args=SFTConfig(
            output_dir=str(OUT / "sft-work"), per_device_train_batch_size=min(batch, AT_ONCE), gradient_accumulation_steps=max(1, batch // AT_ONCE),
            num_train_epochs=1, learning_rate=2e-4, lr_scheduler_type="cosine", warmup_steps=20, logging_steps=25,
            save_strategy="no", report_to="none", max_length=640, bf16=FULL, fp16=HALF, seed=1,
            gradient_checkpointing=False, use_cpu=DEVICE == "cpu",
        ),
    )  # fmt: skip
    trainer.train()
    trainer.save_model(str(OUT / "sft"))
    return trainer.model


def rft(base: str, count: int, steps: int, batch: int, ways: int) -> Any:
    model, words = loaded(base, OUT / "sft", learning=True), tokenizer(base)
    # There is little to learn from questions that it gets right already.
    tried = make(count, RFT_SEED, but_not=seen_before)
    said = answers(model, words, [asking.short_messages(e.question, e.world) for e in tried])
    marks = [score(e, seed, text) for seed, (e, text) in enumerate(zip(tried, said, strict=True))]
    wrong = [i for i, mark in enumerate(marks) if mark < 1]
    fine = [i for i, mark in enumerate(marks) if mark == 1]
    print(
        f"after SFT, {len(fine)} of {count} new made-up questions are right. RFT practises on the other {len(wrong)}",
        flush=True,
    )
    dice = random.Random(1)
    chosen = wrong + dice.sample(fine, min(len(fine), max(8, len(wrong) // 2)))
    dice.shuffle(chosen)
    data = Dataset.from_list(
        [{"prompt": asking.short_messages(tried[i].question, tried[i].world), "number": i} for i in chosen]
    )

    def reward(completions: list[Any], number: list[int], **_more: Any) -> list[float]:
        return [score(tried[i], i, text[0]["content"]) for i, text in zip(number, completions, strict=True)]

    model.enable_input_require_grads()  # Or nothing is learned while saving memory.
    trainer = GRPOTrainer(
        model=model,
        processing_class=words,
        reward_funcs=reward,
        train_dataset=data,
        args=GRPOConfig(
            output_dir=str(OUT / "rft-work"), per_device_train_batch_size=ways,
            gradient_accumulation_steps=batch, num_generations=ways,
            max_completion_length=96, temperature=1.0, max_steps=steps, learning_rate=2e-5, warmup_steps=5,
            logging_steps=5, save_strategy="no", report_to="none", bf16=FULL, fp16=HALF, seed=1, beta=0.0,
            gradient_checkpointing=True, use_cpu=DEVICE == "cpu",
        ),
    )  # fmt: skip
    trainer.train()
    trainer.save_model(str(OUT / "rft"))
    rewards = [entry["reward"] for entry in trainer.state.log_history if "reward" in entry]
    if rewards:
        part = max(1, len(rewards) // 5)
        print(
            f"reward: {statistics.mean(rewards[:part]):.2f} at the start, {statistics.mean(rewards[-part:]):.2f} at the end"
        )
    return trainer.model


def main() -> None:
    options = argparse.ArgumentParser(
        description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter
    )
    options.add_argument("what", choices=("measure", "sft", "rft"))
    options.add_argument("--base", default=BASE)
    options.add_argument("--count", type=int, default=None, help="made-up questions")
    options.add_argument("--steps", type=int, default=200)
    options.add_argument("--batch", type=int, default=None)
    options.add_argument("--ways", type=int, default=8)
    chosen = options.parse_args()
    set_seed(1)
    words = tokenizer(chosen.base)
    if chosen.what == "measure":
        model, name = loaded(chosen.base), "untrained"
    elif chosen.what == "sft":
        model, name = sft(chosen.base, chosen.count or 8000, chosen.batch or 16), "sft"
    else:
        model, name = (
            rft(chosen.base, chosen.count or 2000, chosen.steps, chosen.batch or 4, chosen.ways),
            "rft",
        )
    # `test` has been looked into, so it decides nothing but which of the two is kept. `final` is the result.
    for which in ("test", "final"):
        measure(model, words, name, which, trained=name != "untrained")


if __name__ == "__main__":
    main()
