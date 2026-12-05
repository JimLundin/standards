from checks.base.schema import Malformed
from checks.rules.repository.drift import RUST, TYPESCRIPT
from checks.runtime import decoder
from checks.runtime.decoder import optional
from ordered.types import FrozenOrderedDict
from standards_python.rules.drift import PYTHON
from standards_python.rules.pyproject import Pyproject


def pyproject(text: str | None) -> Pyproject | Malformed | None:
    return optional(decoder.decode_toml, text, Pyproject)


CONFIGURATIONS = FrozenOrderedDict({
    "python": PYTHON,
    "rust": RUST,
    "typescript": TYPESCRIPT,
})
