from ordered.types import FrozenList, FrozenOrderedDict

from checks.core.cargo import METADATA, MetadataPayload, metadata_from
from checks.core.values import Wanted, accepted
from checks.schemas import decoded
lazy from checks.core.cargo import CargoMetadata


def read_metadata(source: str | None) -> CargoMetadata:
    if source is None:
        return metadata_from(MetadataPayload())
    records = decoded(
        FrozenList((Wanted(METADATA, source),)), FrozenOrderedDict()
    )
    return metadata_from(accepted(records, METADATA, source))
