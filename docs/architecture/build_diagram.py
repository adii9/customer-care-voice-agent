"""Builds both architecture diagrams, each as SVG and editable draw.io:
  architecture.svg / .drawio        BMW production target (spec_production.py)
  architecture-demo.svg / .drawio   the demo deployment that infra/terraform builds (spec_demo.py)

    python docs/architecture/build_diagram.py && ./docs/architecture/render.sh
"""

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parent))

import diagram  # noqa: E402
import spec_demo  # noqa: E402
import spec_production  # noqa: E402

if __name__ == "__main__":
    diagram.build(spec_production, "architecture")
    diagram.build(spec_demo, "architecture-demo")
