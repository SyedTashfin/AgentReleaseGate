"""The pinned transitive dependency must not fetch its pricing map on import."""
import os
import subprocess
import sys


def test_retail_import_uses_packaged_cost_map_without_network():
    env = os.environ.copy()
    env.pop("LITELLM_LOCAL_MODEL_COST_MAP", None)
    program = """
import sys
attempts = []
def audit(event, args):
    if event in ('socket.connect', 'socket.getaddrinfo', 'socket.gethostbyname', 'socket.gethostbyaddr'):
        attempts.append(event)
        raise RuntimeError('network forbidden in deterministic import test')
sys.addaudithook(audit)
import agent_release_gate.retail
from litellm.litellm_core_utils.get_model_cost_map import get_model_cost_map_source_info
info = get_model_cost_map_source_info()
assert info['source'] == 'local' and info['is_env_forced'] and info['url'] is None, info
assert attempts == [], attempts
"""
    result = subprocess.run([sys.executable, "-c", program], env=env,
                            capture_output=True, timeout=30)
    assert result.returncode == 0, (result.stdout + result.stderr).decode()
