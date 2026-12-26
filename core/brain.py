"""Dual-model, serialized streaming inference for INTEL.
Fast: Qwen3 1.7B; Deep: Qwen3 4B. Shared conversation memory is in Agent.
No concurrent llama.cpp inference or double generation of an answer.
"""
from pathlib import Path
import gc
import time
import config as cfg
import llama_cpp
from llama_cpp import Llama
try:
    import psutil
except ImportError:
    psutil=None
from config import (AI_NAME, MODEL_PATH, N_GPU_LAYERS, N_THREADS,
                    CONTEXT_SIZE, MAX_TOKENS, TEMPERATURE)


class VisibleText:
    """Filter thinking tags even when the tokenizer splits them across chunks."""
    def __init__(self):
        self.pending = ""
        self.hidden = False

    def feed(self, piece, final=False):
        self.pending += piece
        output = []
        while self.pending:
            marker = "</think>" if self.hidden else "<think>"
            index = self.pending.lower().find(marker)
            if index >= 0:
                if not self.hidden:
                    output.append(self.pending[:index])
                self.pending = self.pending[index+len(marker):]
                self.hidden = not self.hidden
                continue
            hold = 0
            if not final:
                low = self.pending.lower()
                for n in range(1, min(len(marker)-1, len(low))+1):
                    if low.endswith(marker[:n]):
                        hold = n
            end = len(self.pending)-hold
            if not self.hidden:
                output.append(self.pending[:end])
            self.pending = self.pending[end:]
            break
        return "".join(output)


class Brain:
    def __init__(self):
        configured = Path(MODEL_PATH)
        root = configured.parent
        configured_is_fast = "1.7b" in configured.name.lower()
        default_fast = configured if configured_is_fast else root/"Qwen3-1.7B-Q4_K_M.gguf"
        default_deep = root/"Qwen3-4B-Q4_K_M.gguf" if configured_is_fast else configured
        self.paths = {
            "fast": Path(getattr(cfg,"FAST_MODEL_PATH",default_fast)),
            "deep": Path(getattr(cfg,"DEEP_MODEL_PATH",default_deep)),
        }
        self.context_sizes = {
            "fast": min(CONTEXT_SIZE, max(1024,int(getattr(cfg,"FAST_CONTEXT_SIZE",2048)))),
            "deep": CONTEXT_SIZE,
        }
        self.keep_both = bool(getattr(cfg,"KEEP_BOTH_MODELS",True))
        self.auto_balance = bool(getattr(cfg,"AUTO_MEMORY_BALANCE",True))
        self.high_water = max(65.,min(95.,float(getattr(cfg,"RAM_HIGH_WATERMARK",86))))
        self.min_free_bytes = 1536 * 1024**2
        self.models = {}
        self.last_mode = None
        self.last_context_usage = {}
        self.selection_callback = None
        print(f"[{AI_NAME}:BRAIN] Initializing dual neural engine...")
        probe=getattr(llama_cpp,"llama_supports_gpu_offload",None)
        if callable(probe):
            print(f"[{AI_NAME}:BRAIN] GPU offload supported: {probe()}")
        for mode,path in self.paths.items():
            print(f"[{AI_NAME}:BRAIN] {mode.upper()}: {path.name} ({'found' if path.is_file() else 'missing'})")
        if not self.paths["deep"].is_file() and not self.paths["fast"].is_file():
            raise FileNotFoundError("Neither the 1.7B nor the 4B model was found in models/.")
        # Warm the speech model first; defer the larger model until needed.
        # Keep both resident after a successful load; memory errors trigger
        # eviction of the other model and a single retry.
        initial = "fast" if self.paths["fast"].is_file() else "deep"
        mode, model=self._load(initial)
        self._warm_model(mode,model)
        # Move the first DEEP model load and first-token compilation to startup
        # instead of making a spoken request wait for it. Disable in config.py
        # with PRELOAD_DEEP_MODEL=False for a faster startup / lazy deep loading.
        preload=bool(getattr(cfg,"PRELOAD_DEEP_MODEL",True))
        if (preload and self.keep_both and initial=="fast" and self.paths["deep"].is_file()
                and self._can_add_model("deep")):
            try:
                deep_mode,deep_model=self._load("deep")
                if self.keep_both and "fast" in self.models:
                    self._warm_model(deep_mode,deep_model)
                    # Startup warm-up can itself allocate runtime caches.
                    if self._under_pressure():
                        self._unload("deep")
                else:
                    # Allocation recovery or RAM balancing evicted fast.
                    # Restore the small speech model as the startup default.
                    self._unload("deep")
                    mode,model=self._load("fast")
                    self._warm_model(mode,model)
            except Exception as err:
                print(f"[{AI_NAME}:BRAIN] Optional deep preload could not finish: {err}")
                if "fast" not in self.models and self.paths["fast"].is_file():
                    mode,model=self._load("fast")
                    self._warm_model(mode,model)
        print(f"[{AI_NAME}:BRAIN] Routing ready. Loaded: {', '.join(self.models)}")

    def _warm_model(self, mode, model):
        # Tiny local test prompt, never saved or spoken. This can initialize
        # Vulkan pipelines and model runtime caches before the first user turn.
        started=time.perf_counter()
        try:
            model.create_chat_completion(
                messages=[{"role":"user","content":"Say OK.\n/no_think"}],
                max_tokens=2,temperature=0.0,stream=False)
            print(f"[{AI_NAME}:BRAIN] {mode.upper()} warm-up: {time.perf_counter()-started:.2f}s")
        except Exception as err:
            print(f"[{AI_NAME}:BRAIN] {mode.upper()} optional warm-up skipped: {err}")

    def _label(self, mode):
        if mode=="fast":
            return "FAST · 1.7B"
        return "DEEP · 4B"

    def status(self):
        return "\n".join(f"{mode.upper()}: {path.name} — "
            + ("loaded" if mode in self.models else "available" if path.is_file() else "missing")
            for mode,path in self.paths.items())

    def _memory(self):
        if not self.auto_balance or psutil is None:
            return None
        try:
            return psutil.virtual_memory()
        except Exception:
            return None

    def _under_pressure(self):
        vm=self._memory()
        return bool(vm is not None and (
            vm.percent>=self.high_water or vm.available<self.min_free_bytes))

    def _can_add_model(self,mode):
        """Conservative admission estimate on unified-memory PCs.
        File size is only a proxy for model weights; runtime/KV/GPU buffers
        need additional headroom. Existing allocation recovery is retained.
        """
        vm=self._memory()
        if vm is None:
            return True
        try:
            weight_bytes=self.paths[mode].stat().st_size
        except OSError:
            weight_bytes=0
        return (vm.percent<self.high_water and
                vm.available>=weight_bytes+self.min_free_bytes)

    def _balance(self, keep):
        if self._under_pressure():
            for mode in list(self.models):
                if mode!=keep:
                    print(f"[{AI_NAME}:BRAIN] High system RAM: releasing idle {mode.upper()}.")
                    self._unload(mode)

    def trim_idle(self):
        """Called only by the serialized inference worker between requests."""
        if len(self.models)>1 and self._under_pressure():
            before=len(self.models)
            # Prefer the small conversational model for the next wake request.
            self._balance("fast" if "fast" in self.models else next(iter(self.models)))
            return len(self.models)<before
        return False

    def _unload(self, mode):
        model=self.models.pop(mode,None)
        if model is not None:
            try:
                model.close()
            finally:
                del model
                gc.collect()
            print(f"[{AI_NAME}:BRAIN] Unloaded {mode.upper()}")

    def _load(self, requested):
        if requested not in self.paths:
            raise ValueError("Unknown model mode.")
        mode=requested
        if not self.paths[mode].is_file():
            if mode=="fast" and self.paths["deep"].is_file():
                print(f"[{AI_NAME}:BRAIN] Fast model missing; using 4B for this turn.")
                mode="deep"
            else:
                raise FileNotFoundError(f"Deep model not installed: {self.paths[mode].name}")
        if mode in self.models:
            self._balance(mode)
            return mode,self.models[mode]
        other="deep" if mode=="fast" else "fast"
        if not self.keep_both or (other in self.models and not self._can_add_model(mode)):
            if other in self.models and self.keep_both:
                print(f"[{AI_NAME}:BRAIN] Saving RAM: switching models rather than loading both.")
            self._unload(other)
        def create():
            return Llama(model_path=str(self.paths[mode]),
                         n_ctx=self.context_sizes[mode],
                         n_batch=min(256,self.context_sizes[mode]),
                         n_threads=N_THREADS,n_gpu_layers=N_GPU_LAYERS,verbose=False)
        print(f"[{AI_NAME}:BRAIN] Loading {mode.upper()} model...")
        started=time.perf_counter()
        try:
            model=create()
        except Exception as first_error:
            if other not in self.models:
                raise
            # Recover from an allocation failure without leaving two hot
            # model contexts in memory. Surface any second load failure.
            print(f"[{AI_NAME}:BRAIN] Second model load failed; switching to one resident model: {first_error}")
            self.keep_both=False
            self._unload(other)
            model=create()
        self.models[mode]=model
        self._balance(mode)
        print(f"[{AI_NAME}:BRAIN] {mode.upper()} ready (load {time.perf_counter()-started:.2f}s)")
        return mode, model

    @property
    def model(self):
        # Backward-compatible interface for local OCR and the reviewed editor.
        # Both are advanced tasks and use the larger model by default.
        return self._load("deep")[1]

    def token_count(self, messages, model=None):
        model=self.model if model is None else model
        return sum(len(model.tokenize(m["content"].encode("utf-8"),
                    add_bos=False)) + 12 for m in messages)

    def generate(self, messages, on_chunk=None, max_tokens=None, temperature=None,
                 model_mode="deep"):
        """Route exactly one generation to the requested model and stream text.
        All inference remains serialized on the existing IntelWorker thread.
        """
        mode,model=self._load(model_mode)
        self.last_mode=mode
        if self.selection_callback is not None:
            self.selection_callback(self._label(mode))
        print(f"[{AI_NAME}:BRAIN] Generating with {self._label(mode)}")
        messages = [m.copy() for m in messages]
        if not messages:
            raise ValueError("No messages provided.")
        messages[-1]["content"] += "\n/no_think"
        size=self.context_sizes[mode]
        limit = int(MAX_TOKENS if max_tokens is None else max_tokens)
        limit = max(32, min(limit, MAX_TOKENS, size//2))
        budget = size - limit - 160
        while self.token_count(messages,model) > budget:
            if len(messages) >= 4:
                del messages[1:3]
            else:
                return "Input exceeds this model's context capacity. Please shorten it or use Deep mode."
        self.last_context_usage={"prompt_tokens":int(self.token_count(messages,model)),
                                 "capacity":int(size),"reserved_output":int(limit),
                                 "mode":mode}
        response = model.create_chat_completion(
            messages=messages,max_tokens=limit,
            temperature=TEMPERATURE if temperature is None else temperature,
            top_p=0.8,top_k=20,stream=True)
        visible=VisibleText()
        parts=[]
        for event in response:
            choices=event.get("choices") or []
            if not choices:
                continue
            piece=choices[0].get("delta",{}).get("content") or ""
            clean=visible.feed(piece)
            if clean:
                parts.append(clean)
                if on_chunk:
                    on_chunk(clean)
        tail=visible.feed("",final=True)
        if tail:
            parts.append(tail)
            if on_chunk:
                on_chunk(tail)
        # Never release the model currently generating. The worker serializes
        # all generation, so other resident models are idle here.
        self._balance(mode)
        return "".join(parts).strip() or "No complete response generated."

    def shutdown(self):
        for mode in list(self.models):
            self._unload(mode)
        print(f"[{AI_NAME}:BRAIN] Both neural engines offline.")
