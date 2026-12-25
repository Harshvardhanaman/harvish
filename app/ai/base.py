from abc import ABC, abstractmethod


class AIProvider(ABC):
    """Common interface so Harvish is never locked to one AI vendor."""

    provider_name: str
    model_name: str

    @abstractmethod
    def generate(self, prompt: str, system_instruction: str | None = None) -> str:
        """Return a text reply for the given prompt."""
