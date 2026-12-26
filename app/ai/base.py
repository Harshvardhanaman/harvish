from abc import ABC, abstractmethod


class AIProvider(ABC):
    """Common interface so Harvish is never locked to one AI vendor."""

    provider_name: str
    model_name: str
    embedding_model: str
    embedding_dimensions: int

    @abstractmethod
    def generate(self, prompt: str, system_instruction: str | None = None) -> str:
        """Return a text reply for the given prompt."""

    @abstractmethod
    def embed(
        self,
        texts: list[str],
        task_type: str = "RETRIEVAL_DOCUMENT",
    ) -> list[list[float]]:
        """Return one embedding vector per input string."""
