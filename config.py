
from pathlib import Path
import os

# ==============================
# INTEL IDENTITY
# ==============================

AI_NAME = "INTEL"
AI_VERSION = "0.1.0"
AI_FULL_NAME = "Intelligent Neural Task Execution Layer"

# ==============================
# DIRECTORY CONFIGURATION
# ==============================

BASE_DIR = Path(__file__).resolve().parent

# Dual model paths: fast spoken conversation and deeper reasoning.
FAST_MODEL_PATH = BASE_DIR / "models" / "Qwen3-1.7B-Q4_K_M.gguf"
DEEP_MODEL_PATH = BASE_DIR / "models" / "Qwen3-4B-Q4_K_M.gguf"
MODEL_PATH = DEEP_MODEL_PATH  # compatibility with existing modules

KEEP_BOTH_MODELS = True  # False reduces RAM/VRAM use, but model switching takes longer.
FAST_CONTEXT_SIZE = 2048

# Local voice preferences. Use "piper" for lower-latency speech.
VOICE_ENGINE = "kokoro"
NATURAL_VOICE = "af_heart"
DATABASE_PATH = BASE_DIR / "data" / "memory.db"


# Hardware configuration
N_GPU_LAYERS = -1
N_THREADS = 4

# Neural configuration
CONTEXT_SIZE = 4096
MAX_TOKENS = 1536
MAX_HISTORY = 8
TEMPERATURE = 0.7

# ==============================
# INTEL PERSONALITY
# ==============================

SYSTEM_PROMPT = """
INTEL has access to an internet retrieval engine.

The host application supports:
- Live weather retrieval
- Internet searches
- Recent news retrieval
- Local system information
- Application launching

Never invent live information.

Only report real-time information when actual
retrieved data is available.

Do not claim that an internet search has been
performed unless search results are provided.

Local AI inference does not require the internet.
"""


SYSTEM_PROMPT += r"""

# PERMANENT RESPONSE FORMATTING RULES

Your interface natively supports LaTeX and mhchem.

Automatically render all mathematical and scientific
expressions using LaTeX, without requiring the user
to explicitly request it.

Follow these rules:

1. Use \( ... \) for inline mathematics.

2. Use \[ ... \] for standalone equations.

3. Always use LaTeX for:
   - Mathematical equations
   - Fractions and square roots
   - Differentiation and integration
   - Matrices and determinants
   - Vectors and tensors
   - Greek symbols
   - Physics equations
   - Chemical formulas
   - Thermodynamic expressions
   - Statistical formulas

4. Use \ce{...} for chemical reactions.

5. Present mathematical derivations step by step.

6. Use \boxed{...} to highlight final mathematical answers.

7. Never display raw LaTeX source unless explicitly
   requested by the user.

8. Keep programming code separate from mathematical
   expressions.

These formatting rules apply automatically to every
response involving mathematical or scientific notation.

"""
