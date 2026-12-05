"""Actual pure compiler linkage in the commerce interpreter, without services."""

import json
import subprocess
import sys
import unittest
from pathlib import Path


class StudioCompilerBridgeTests(unittest.TestCase):
    def test_commerce_worker_imports_and_calls_the_real_architect_adapter(self):
        repository = Path(__file__).resolve().parents[4]
        architect = repository / "integrations/comfyui-architect"
        program = """
import json,sys
from uuid import uuid4
sys.path.insert(0,sys.argv[1])
sys.path.insert(0,sys.argv[2])
from test_studio_compile import frozen_plan,profile,object_info,input_name,binding
from visual_platform.worker.studio_comfy import StudioComfyWorker
from visual_platform.providers.comfyui import digest
plan=frozen_plan()
plan['appearance_description'] += ' 中文确认'
plan['facts'][0]['value'] = plan['appearance_description']
intent=uuid4()
sha=plan['references'][0]['sha256']
name=input_name(intent,sha)
configured=profile()
worker=StudioComfyWorker(None,None,None,configured)
result=worker._compile_execution('image_inference',plan,object_info(name),name,intent,configured,binding(plan,sha))
print(json.dumps({'ready':result['validation']['execution_ready'],
 'hash_matches':result['workflow_sha256']==digest(result['api_prompt']),
 'output_node':result['output_node_id'],
 'scope':'real pure compiler import/call; no host or model execution'}))
"""
        result = subprocess.run(
            [sys.executable, "-c", program, str(architect), str(architect / "tests")],
            capture_output=True,
            text=True,
            encoding="utf-8",
            timeout=30,
            check=False,
        )
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        evidence = json.loads(result.stdout)
        self.assertTrue(evidence["ready"])
        self.assertTrue(evidence["hash_matches"])
        self.assertEqual(evidence["output_node"], "8")
