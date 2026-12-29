"""Joins what was learned with the model it was learned on, in one file that Ollama can run on an ordinary computer.

Needs torch, safetensors, gguf and huggingface_hub, and 5 GB of disk, but little memory: one part of the model at a time.
Numbers are kept with 8 bits instead of 16, which halves the file.

    python join.py rft                                       (or sft)
    ollama create ask-archive -f trained/Modelfile
    python measure.py final ask-archive --trained
"""

# ruff: noqa: E501
from __future__ import annotations

import json
import sys
from pathlib import Path
from typing import Any

import gguf
import numpy as np
import torch
from huggingface_hub import snapshot_download
from safetensors import safe_open

BASE = "Qwen/Qwen2.5-1.5B-Instruct"
HERE = Path(__file__).parent / "trained"
Q8, F32 = gguf.GGMLQuantizationType.Q8_0, gguf.GGMLQuantizationType.F32
# The same form of a conversation as in training.
MODELFILE = '''FROM ./ask-archive.gguf
TEMPLATE """{{ range .Messages }}<|im_start|>{{ .Role }}
{{ .Content }}<|im_end|>
{{ end }}<|im_start|>assistant
"""
PARAMETER stop <|im_end|>
PARAMETER temperature 0
'''


def describe(out: gguf.GGUFWriter, base: Path) -> None:
    """How the model is built, and its words."""
    config: dict[str, Any] = json.loads((base / "config.json").read_text(encoding="utf-8"))
    out.add_name("ask-archive")
    out.add_license("apache-2.0")
    out.add_block_count(config["num_hidden_layers"])
    out.add_context_length(config["max_position_embeddings"])
    out.add_embedding_length(config["hidden_size"])
    out.add_feed_forward_length(config["intermediate_size"])
    out.add_head_count(config["num_attention_heads"])
    out.add_head_count_kv(config["num_key_value_heads"])
    out.add_rope_freq_base(config["rope_theta"])
    out.add_layer_norm_rms_eps(config["rms_norm_eps"])
    out.add_file_type(gguf.LlamaFileType.MOSTLY_Q8_0)

    read = json.loads((base / "tokenizer.json").read_text(encoding="utf-8"))
    words = {number: word for word, number in read["model"]["vocab"].items()}
    added = {one["id"]: one for one in read["added_tokens"]}
    tokens, types = [], []
    for number in range(config["vocab_size"]):
        if number in added:
            tokens.append(added[number]["content"])
            types.append(gguf.TokenType.CONTROL if added[number]["special"] else gguf.TokenType.USER_DEFINED)
        elif number in words:
            tokens.append(words[number])
            types.append(gguf.TokenType.NORMAL)
        else:
            tokens.append(f"[PAD{number}]")
            types.append(gguf.TokenType.UNUSED)
    out.add_tokenizer_model("gpt2")
    out.add_tokenizer_pre("qwen2")
    out.add_token_list(tokens)
    out.add_token_types(types)
    out.add_token_merges([one if isinstance(one, str) else " ".join(one) for one in read["model"]["merges"]])
    out.add_eos_token_id(config["eos_token_id"])
    out.add_bos_token_id(config["bos_token_id"])
    out.add_pad_token_id(config["bos_token_id"])
    out.add_add_bos_token(False)


def main() -> None:
    learned_in, base = HERE / sys.argv[1], HERE / "base"
    if not (base / "model.safetensors").exists():
        snapshot_download(
            BASE, local_dir=base, allow_patterns=["*.json", "*.txt", "*.safetensors", "LICENSE"]
        )
    settings = json.loads((learned_in / "adapter_config.json").read_text(encoding="utf-8"))
    scale = settings["lora_alpha"] / settings["r"]
    out = gguf.GGUFWriter(HERE / "ask-archive.gguf", "qwen2")
    describe(out, base)
    theirs = gguf.get_tensor_name_map(gguf.MODEL_ARCH.QWEN2, 28)
    with (
        safe_open(base / "model.safetensors", "pt") as model,
        safe_open(learned_in / "adapter_model.safetensors", "pt") as learned,
    ):
        names, changes, used = list(model.keys()), set(learned.keys()), set()
        kinds = {}
        for name in names:
            shape = model.get_slice(name).get_shape()
            kinds[name] = Q8 if len(shape) == 2 else F32
            stored = gguf.quant_shape_to_byte_shape(shape, Q8) if kinds[name] == Q8 else shape
            size = int(np.prod(stored)) * (1 if kinds[name] == Q8 else 4)
            called = theirs.get_name(name, (".weight", ".bias"))
            if called is None:
                raise SystemExit(f"no place for {name}")
            out.add_tensor_info(
                called, stored, np.dtype(np.uint8 if kinds[name] == Q8 else np.float32), size, kinds[name]
            )
        out.write_header_to_file()
        out.write_kv_data_to_file()
        out.write_ti_data_to_file()
        for name in names:
            weight = model.get_tensor(name).float()
            stem = f"base_model.model.{name.removesuffix('.weight')}"
            pair = [f"{stem}.lora_{side}.weight" for side in "BA"]
            if pair[0] in changes:
                b, a = (learned.get_tensor(one).float() for one in pair)
                weight += torch.matmul(b, a) * scale
                used.update(pair)
            out.write_tensor_data(gguf.quants.quantize(weight.numpy(), kinds[name]))
    out.close()
    if used != changes:
        raise SystemExit(f"{len(changes - used)} parts of what was learned belong nowhere")
    (HERE / "Modelfile").write_text(MODELFILE, encoding="utf-8", newline="\n")
    print(f"joined {len(used) // 2} changed parts of {len(names)}")


if __name__ == "__main__":
    main()
