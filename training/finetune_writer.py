"""Train a small writing model of our own, free, on Kaggle or Google Colab's free GPU (sprint 7, phase E).

It learns to write like the texts you approved: form answers ("Short introduction"), email opening lines and CV lines,
from texts.jsonl in your private Hugging Face dataset (made weekly by `python -m app.hosted training`). Run it once
there are about 200 texts; with fewer it only learns to repeat them.

On Kaggle (30 free GPU hours a week) or Colab (free T4), in a notebook cell:

    !pip install -q "unsloth[colab-new]" trl datasets huggingface_hub
    import os; os.environ["HF_TOKEN"] = "<your Hugging Face token: read your dataset, write your model repo>"
    !python finetune_writer.py --dataset <your-hf-name>/elakku-data --user u1 --out <your-hf-name>/elakku-writer

It fine-tunes Qwen2.5-1.5B-Instruct with LoRA (a few MB of extra weights, about 20 minutes on a T4), then saves a
4-bit GGUF file to a private model repo. On the laptop:

    huggingface-cli download <your-hf-name>/elakku-writer elakku-writer.Q4_K_M.gguf --local-dir ~/elakku-writer
    printf 'FROM ./elakku-writer.Q4_K_M.gguf\\n' > ~/elakku-writer/Modelfile
    ollama create elakku-writer -f ~/elakku-writer/Modelfile

and set OLLAMA_MODEL=elakku-writer for Elakku: the free chain (app/ai.py) then uses our model whenever the online ones
are busy, privately, and every sentence it writes is still checked against your profile before you see it.
"""
import argparse
import json
import os

MIN_TEXTS = 200


def examples(path: str) -> list[dict]:
    """Chat examples: the task as Elakku asks it, the answer you approved."""
    out = []
    for line in open(path, encoding="utf-8"):
        t = json.loads(line)
        if t["kind"] in ("ai_form_answer", "your_form_answer") and t.get("text"):
            ask = f"Job: {t.get('job_title', '')} at {t.get('company', '')}\nQuestion on the application form: {t['question']}"
        elif t["kind"] == "approved_cv":
            ask = f"Write my CV for: {t.get('job_title', '')} at {t.get('company', '')}"
        else:
            continue
        out.append({"messages": [{"role": "system", "content": "You write job applications for the candidate, from their profile only."},
                                 {"role": "user", "content": ask}, {"role": "assistant", "content": t["text"]}]})
    return out


def main() -> None:
    a = argparse.ArgumentParser()
    a.add_argument("--dataset", required=True)
    a.add_argument("--user", default="u1")
    a.add_argument("--out", required=True)
    a.add_argument("--base", default="unsloth/Qwen2.5-1.5B-Instruct")
    a.add_argument("--force", action="store_true", help="train even with fewer than 200 texts")
    args = a.parse_args()
    from huggingface_hub import hf_hub_download
    path = hf_hub_download(args.dataset, f"training/{args.user}/texts.jsonl", repo_type="dataset", token=os.environ["HF_TOKEN"])
    data = examples(path)
    print(f"{len(data)} examples")
    if len(data) < MIN_TEXTS and not args.force:
        raise SystemExit(f"Only {len(data)} texts: wait for {MIN_TEXTS} (or --force to try anyway).")
    from datasets import Dataset
    from trl import SFTConfig, SFTTrainer
    from unsloth import FastLanguageModel
    model, tok = FastLanguageModel.from_pretrained(args.base, max_seq_length=2048, load_in_4bit=True)
    model = FastLanguageModel.get_peft_model(model, r=16, lora_alpha=16, lora_dropout=0,
                                             target_modules=["q_proj", "k_proj", "v_proj", "o_proj", "gate_proj", "up_proj", "down_proj"])
    ds = Dataset.from_list(data).map(lambda e: {"text": tok.apply_chat_template(e["messages"], tokenize=False)})
    SFTTrainer(model=model, tokenizer=tok, train_dataset=ds,
               args=SFTConfig(dataset_text_field="text", per_device_train_batch_size=2, gradient_accumulation_steps=4,
                              num_train_epochs=3, learning_rate=2e-4, logging_steps=10, output_dir="out")).train()
    model.push_to_hub_gguf(args.out, tok, quantization_method="q4_k_m", token=os.environ["HF_TOKEN"], private=True)
    print(f"Saved to https://huggingface.co/{args.out} (private)")


if __name__ == "__main__":
    main()
