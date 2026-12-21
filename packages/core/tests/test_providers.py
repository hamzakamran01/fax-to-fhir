from faxfhir_core.providers import FHIRAdapter, LLMProvider, ObjectStore, OCRProvider


def test_protocols_are_runtime_checkable() -> None:
    class FakeStore:
        def put(self, *, key: str, data: bytes, content_type: str) -> None: ...
        def get(self, *, key: str) -> bytes:
            return b""

        def exists(self, *, key: str) -> bool:
            return False

        def delete(self, *, key: str) -> None: ...

    assert isinstance(FakeStore(), ObjectStore)
    assert not isinstance(object(), FHIRAdapter)
    assert not isinstance(object(), LLMProvider)
    assert not isinstance(object(), OCRProvider)
