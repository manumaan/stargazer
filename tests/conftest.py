"""Shared test fixtures.

Lambda handlers are deployed as standalone zip assets, each with its own
module literally named `handler.py`. Plain `sys.path` + `import handler`
would collide across test files (module caching by name), so each handler
is loaded under a unique module name via importlib.
"""

import importlib.util
import os
import sys
from pathlib import Path

import pytest

# boto3 clients are constructed at module import time in some handlers;
# give them a region so tests don't need real AWS credentials/config.
os.environ.setdefault("AWS_DEFAULT_REGION", "us-east-1")

REPO_ROOT = Path(__file__).resolve().parent.parent
LAMBDAS_DIR = REPO_ROOT / "lambdas"


def _load_lambda_module(lambda_name: str):
    lambda_dir = LAMBDAS_DIR / lambda_name
    if str(lambda_dir) not in sys.path:
        sys.path.insert(0, str(lambda_dir))

    module_name = f"_lambda_{lambda_name}_handler"
    spec = importlib.util.spec_from_file_location(module_name, lambda_dir / "handler.py")
    module = importlib.util.module_from_spec(spec)
    sys.modules[module_name] = module
    spec.loader.exec_module(module)
    return module


@pytest.fixture
def load_lambda():
    return _load_lambda_module
