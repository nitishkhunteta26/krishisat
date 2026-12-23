# Deploying CropSeek-LLM as the advice backend

KrishiSat's task-writer LLM is **pluggable**. By default it uses Qwen2.5-7B on
the free HF serverless router. To swap in [CropSeek-LLM](https://huggingface.co/persadian/CropSeek-LLM)
(a domain-tuned agri model) you deploy it once on an **HF Inference Endpoint**
and flip four env vars — **no code change**.

CropSeek is a **LoRA adapter** on `deepseek-ai/DeepSeek-R1-Distill-Qwen-7B`, so
there are two one-time steps: (1) merge the adapter into the base and push a
private model repo, (2) deploy that repo on an endpoint. Then wire it up.

> **Cost sanity check first.** An L4 endpoint is ~$0.80/hr, billed per-minute,
> with **scale-to-zero** (paused = $0). With our 3-hour task cache, light traffic
> runs ~$20–75/mo; always-on is ~$576/mo. Cold-start after idle is ~1–3 min for a
> 7B — our cache hides most of it, but the first open after a pause is slow.
> CropSeek's DARJYO licence requires attribution in any deployment.

---

## 1. Merge the LoRA adapter → a deployable model

TGI (the endpoint's serving container) needs full weights, not an adapter. Merge
once on any machine with ~20 GB RAM/VRAM (a Colab/T4 or a rented GPU box; ~10 min):

```python
# pip install "transformers>=4.44" peft torch huggingface_hub
from peft import PeftModel
from transformers import AutoModelForCausalLM, AutoTokenizer
import torch

BASE = "deepseek-ai/DeepSeek-R1-Distill-Qwen-7B"
ADAPTER = "persadian/CropSeek-LLM"
OUT = "cropseek-merged"

tok = AutoTokenizer.from_pretrained(BASE)
base = AutoModelForCausalLM.from_pretrained(BASE, torch_dtype=torch.float16, device_map="auto")
merged = PeftModel.from_pretrained(base, ADAPTER).merge_and_unload()
merged.save_pretrained(OUT, safe_serialization=True)
tok.save_pretrained(OUT)

# push to a PRIVATE repo (attribution to DARJYO / Darshani Persadh in the card)
merged.push_to_hub("YOURORG/cropseek-merged", private=True)
tok.push_to_hub("YOURORG/cropseek-merged", private=True)
```

## 2. Create the Inference Endpoint

In the HF UI → **Inference Endpoints → New**:

- **Model:** `YOURORG/cropseek-merged`
- **Container:** *Text Generation Inference (TGI)* — exposes an OpenAI-compatible
  `/v1/chat/completions` (the "Messages API"), which is exactly what our client speaks.
- **Hardware:** **GPU · Nvidia L4 (24 GB)** — fits a 7B in fp16 comfortably.
  (T4 16 GB works but is tight; A10G if you want headroom/throughput.)
- **Autoscaling:** min replicas **0** (scale-to-zero), max **1**; idle timeout ~15 min.
- **Security:** *Protected* (token required).

Wait for status **Running**, then copy the **Endpoint URL**, e.g.
`https://ab12cd34.us-east-1.aws.endpoints.huggingface.cloud`.

**Smoke-test it** (note the `/v1` suffix):

```bash
curl https://ab12cd34.....endpoints.huggingface.cloud/v1/chat/completions \
  -H "Authorization: Bearer hf_XXXX" -H "Content-Type: application/json" \
  -d '{"model":"tgi","messages":[{"role":"user","content":"Reply with JSON {\"ok\":true}"}],"max_tokens":200}'
```

You should get a `choices[0].message.content`. R1-distill models prepend a
`<think>…</think>` block — that's expected; our app strips it (step 3).

## 3. Point KrishiSat at it

On the box (`/opt/krishisat/.env`), add:

```
ADVICE_BASE_URL=https://ab12cd34.....endpoints.huggingface.cloud/v1
ADVICE_MODEL=tgi
ADVICE_TOKEN=hf_XXXX            # can be the same HF token; omit to reuse HF_API_TOKEN
ADVICE_STRIP_THINK=true         # CropSeek is a reasoning model
```

Restart: `cd /opt/krishisat && docker compose up -d`.

That's it — the task-writer now uses CropSeek. Verify:

```bash
curl -H "X-API-Key: <app-key>" https://krishisat.purplesweetbox.com/api/fields/5/tasks
# -> "generated_by":"huggingface", "model":"tgi"
```

To **revert to Qwen**, blank `ADVICE_BASE_URL`/`ADVICE_MODEL` (and
`ADVICE_STRIP_THINK=false`) and restart. Any endpoint error/timeout already falls
back to the grounded rule-based tasks automatically.

---

## How it maps to the code

- `app/config.py` — `advice_base_url / advice_model / advice_token /
  advice_strip_think`, each falling back to the `hf_*` values
  (`advice_url`, `advice_model_name`, `advice_key`, `advice_enabled`).
- `app/services/tasks.py` — `_hf_polish` posts to `advice_url` with
  `advice_model_name`; `_strip_think` removes `<think>…</think>` when
  `advice_strip_think` is on; on any failure it returns `None` and the grounded
  signals are used. LLM output is cached 3 h on the signal fingerprint + model.

## A/B against Qwen

Both are "huggingface" to the API; the `model` field distinguishes them
(`Qwen/Qwen2.5-7B-Instruct` vs `tgi`). Flip `ADVICE_*` and compare the `tasks`
output on the same fields. Watch two things with CropSeek: **latency** (reasoning
tokens + cold starts) and **JSON discipline** (R1 models sometimes over-explain —
`_strip_think` + our tolerant extractor handle the common cases).

## Cheaper alternative for bursty traffic

If cold-start latency or idle cost bites, per-second serverless GPU platforms
(Modal / Replicate / RunPod) often suit spiky low volume better than a dedicated
endpoint. Serve the merged model there behind an OpenAI-compatible shim and point
`ADVICE_BASE_URL` at it — same four env vars.
