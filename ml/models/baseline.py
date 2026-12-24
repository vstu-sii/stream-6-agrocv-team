"""One local NF4 generation with the frozen lab1 observations_first prompt."""

import hashlib
import time
from importlib.metadata import version

from experiments import run_probe
from experiments.lab2_spikes import strict_answer
from experiments.run_probe import DEFAULT_CLASSES, SYSTEM, make_prompt

from ml.contract import VERSION, Fault

PROMPT_VERSION = "observations_first-lab1"
TAXONOMY = "apple-cherry-v1"


def prompt_for(crop):
    return make_prompt({"crop": crop, "classes": DEFAULT_CLASSES[crop]}, "observations_first")


def validate(raw, crop, ended):
    if not ended:
        raise Fault("OUTPUT_REJECTED", reason="Missing EOS")
    try:
        return strict_answer(raw, DEFAULT_CLASSES[crop], run_probe)
    except (KeyError, ValueError, TypeError, RecursionError) as exc:
        raise Fault("OUTPUT_REJECTED", reason=str(exc)) from None


class Baseline:
    def __init__(self, profile):
        if not profile.available():
            raise Fault("MODEL_UNAVAILABLE")
        import torch

        if not torch.cuda.is_available() or not torch.cuda.is_bf16_supported():
            raise Fault("CUDA_UNAVAILABLE")
        from transformers import (
            AutoConfig,
            AutoProcessor,
            BitsAndBytesConfig,
            Qwen3VLForConditionalGeneration,
        )

        self.torch = torch
        self.profile = profile
        options = dict(local_files_only=True, trust_remote_code=False)
        config = AutoConfig.from_pretrained(profile.path, **options)
        expected = 2560 if profile.profile == "qwen3-vl-4b-nf4" else 2048
        if config.model_type != "qwen3_vl" or config.text_config.hidden_size != expected:
            raise Fault("MODEL_UNAVAILABLE")
        self.processor = AutoProcessor.from_pretrained(profile.path, **options)
        self.processor.image_processor.size = {"shortest_edge": 65536, "longest_edge": 589824}
        torch.backends.cudnn.benchmark = False
        torch.backends.cuda.matmul.allow_tf32 = False
        self.model = Qwen3VLForConditionalGeneration.from_pretrained(
            profile.path,
            **options,
            device_map={"": 0},
            dtype=torch.bfloat16,
            attn_implementation="sdpa",
            use_safetensors=True,
            quantization_config=BitsAndBytesConfig(
                load_in_4bit=True,
                bnb_4bit_quant_type="nf4",
                bnb_4bit_compute_dtype=torch.bfloat16,
                bnb_4bit_use_double_quant=True,
            ),
        ).eval()
        torch.cuda.synchronize()
        self.runtime = {
            "gpu": torch.cuda.get_device_name(0),
            "cuda": torch.version.cuda,
            "packages": {
                k: version(k)
                for k in (
                    "torch",
                    "torchvision",
                    "transformers",
                    "accelerate",
                    "bitsandbytes",
                    "Pillow",
                )
            },
            "processor": type(self.processor).__name__,
            "tokenizer": type(self.processor.tokenizer).__name__,
            "precision": "nf4-double/bfloat16",
            "seed": 42,
            "max_new_tokens": 384,
            "num_beams": 1,
            "do_sample": False,
        }

    def generate(self, image, crop, emit):
        from transformers import set_seed

        torch = self.torch
        set_seed(42)
        torch.cuda.reset_peak_memory_stats()
        start = time.perf_counter()
        prompt = prompt_for(crop)
        messages = [
            {"role": "system", "content": [{"type": "text", "text": SYSTEM}]},
            {"role": "user", "content": [{"type": "image"}, {"type": "text", "text": prompt}]},
        ]
        rendered = self.processor.apply_chat_template(
            messages, tokenize=False, add_generation_prompt=True
        )
        inputs = self.processor(text=[rendered], images=[image], return_tensors="pt")
        input_tokens = int(inputs.attention_mask.sum())
        visual_tokens = int((inputs.input_ids == self.model.config.image_token_id).sum())
        counts = dict(input_tokens=input_tokens, visual_tokens=visual_tokens)
        emit(
            {
                "prompt": rendered,
                "prompt_sha256": hashlib.sha256(rendered.encode()).hexdigest(),
                "image_grid_thw": inputs.image_grid_thw.tolist(),
                **counts,
                "processed_sha256": hashlib.sha256(
                    inputs.pixel_values.contiguous().view(torch.uint8).numpy()
                ).hexdigest(),
            }
        )
        if not 1 <= visual_tokens <= input_tokens <= 3712:
            raise Fault("CONTEXT_LIMIT")
        inputs = inputs.to("cuda:0")
        torch.cuda.synchronize()
        before = time.perf_counter()
        emit({"generation_started": True, "preprocess_ms": (before - start) * 1000})
        with torch.inference_mode():
            output = self.model.generate(
                **inputs, max_new_tokens=384, do_sample=False, num_beams=1, use_cache=True
            )
        torch.cuda.synchronize()
        generate_ms = (time.perf_counter() - before) * 1000
        tokens = output[0, inputs.input_ids.shape[1] :]
        raw = self.processor.decode(
            tokens, skip_special_tokens=True, clean_up_tokenization_spaces=False
        )
        eos = self.model.generation_config.eos_token_id
        ended = len(tokens) > 0 and int(tokens[-1]) in (eos if isinstance(eos, list) else [eos])
        emit(
            {
                "raw_answer": raw,
                "output_tokens": len(tokens),
                "eos": ended,
                "generate_ms": generate_ms,
                "peak_allocated_bytes": torch.cuda.max_memory_allocated(),
                "peak_reserved_bytes": torch.cuda.max_memory_reserved(),
            }
        )
        result = validate(raw, crop, ended)
        execution = {
            **counts,
            "output_tokens": len(tokens),
            "profile": self.profile.profile,
            "model_revision": self.profile.revision,
            "prompt_version": PROMPT_VERSION,
            "schema_version": VERSION,
            "taxonomy_version": TAXONOMY,
            "processing_ms": (time.perf_counter() - start) * 1000,
        }
        return result, execution
