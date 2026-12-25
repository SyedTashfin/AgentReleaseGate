"""Local synthetic evaluation package."""

import os

# τ² imports LiteLLM, whose default cost-map lookup otherwise tries the public
# network during import. Use the bundled map unless the operator explicitly
# overrides the setting. This is process-local, not a change to user config.
os.environ.setdefault("LITELLM_LOCAL_MODEL_COST_MAP", "True")
