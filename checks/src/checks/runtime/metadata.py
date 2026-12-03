from checks.rules.rust.cargo import MetadataPayload, metadata_of
from checks.runtime.decoder import decode_json
from checks.runtime.schemas import optional
lazy from checks.rules.rust.cargo import CargoMetadata


def read_metadata(source: str | None) -> CargoMetadata:
    return metadata_of(optional(decode_json, source, MetadataPayload))
