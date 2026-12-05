from ordered.types import FrozenOrderedDict
from standards_python.rules.drift import PYTHON

from checks.rules.rust.drift import RUST
from checks.rules.typescript.drift import TYPESCRIPT

CONFIGURATIONS = FrozenOrderedDict({
    "python": PYTHON,
    "rust": RUST,
    "typescript": TYPESCRIPT,
})
