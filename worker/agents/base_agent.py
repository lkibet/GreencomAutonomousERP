"""Contract between the supervisor and a department-specific reasoning module."""

from abc import ABC, abstractmethod


class BaseModuleAgent(ABC):
    """Agents analyze a BC snapshot and return a field patch. The supervisor owns its ETag."""

    @property
    @abstractmethod
    def module_name(self) -> str:
        """Match the stable BC module enum used for routing."""

    @abstractmethod
    def get_tools(self) -> list:
        """Declare the OpenAI-compatible tools this module may request."""

    @abstractmethod
    def system_prompt(self) -> str:
        """Supply the module's analysis instructions independently of job input."""

    @abstractmethod
    def process_job(self, job_payload: dict) -> dict:
        """Return review, intervention or failure fields for the supplied BC entity."""
