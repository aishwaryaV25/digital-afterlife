"""Vault settings, read from AFTERLIFE_* environment variables."""

from __future__ import annotations

import os
import socket
from functools import cached_property
from pathlib import Path
from typing import Any, Literal

from pydantic import BaseModel, Field, SecretStr, field_validator, model_validator
from pydantic_settings import BaseSettings, SettingsConfigDict

from afterlife.core.erasure import Policy


class NodeAddress(BaseModel):
    """Where one storage node lives, and which failure domain it shares with others."""

    name: str = Field(pattern=r"^[a-z0-9][a-z0-9.-]{0,62}$")
    url: str
    zone: str
    secret: SecretStr

    @model_validator(mode="before")
    @classmethod
    def _from_a_variable(cls, given: Any) -> Any:
        """Take the secret from the variable named in secret_env, where nothing in it has to be escaped."""
        if isinstance(given, dict) and "secret_env" in given:
            name = given["secret_env"]
            if not os.environ.get(str(name)):
                raise ValueError(f"{name}, which should hold the secret, is not set")
            return {key: value for key, value in given.items() if key != "secret_env"} | {
                "secret": os.environ[name]
            }
        return given


class PolicyOption(BaseModel):
    """A storage policy people can choose when they add something."""

    id: str
    label: str
    k: int
    n: int

    @property
    def policy(self) -> Policy:
        return Policy(self.k, self.n)


DEFAULT_POLICIES = [
    PolicyOption(id="copies-3", label="Three copies", k=1, n=3),
    PolicyOption(id="copies-5", label="Five copies", k=1, n=5),
    PolicyOption(id="coded-3-5", label="Coded, any 3 of 5", k=3, n=5),
]


class Settings(BaseSettings):
    # What was given can hold secrets, and an error about something else would show them.
    model_config = SettingsConfigDict(
        env_prefix="AFTERLIFE_", env_nested_delimiter="__", hide_input_in_errors=True
    )

    data: Path = Path("data/vault")
    database_url: str = ""
    shared: bool = Field(default=False, description="Whether other vaults use the same PostgreSQL database")
    instance: str = Field(
        default_factory=lambda: socket.gethostname()[:80],
        min_length=1,
        max_length=80,
        description="What to call this vault among those that share a database",
    )
    key_file: Path | None = Field(
        default=None, description="The signing key, if it is not in the data folder"
    )
    silent_after_seconds: float = Field(
        default=30.0, ge=12, description="How long a vault may be silent before the others count it as gone"
    )
    drain_seconds: float = Field(
        default=0.0, ge=0, description="How long to keep serving after being told to stop"
    )
    stop_seconds: int = Field(default=3, gt=0, description="How long requests may take to finish after that")
    nodes: list[NodeAddress]
    policies: list[PolicyOption] = DEFAULT_POLICIES
    name: str = Field(default="vault.afterlife.local", pattern=r"^[a-z0-9][a-z0-9.-]{0,62}$")

    max_upload: int = Field(default=512 << 20, gt=0)
    encrypt: bool = Field(
        default=True, description="Whether to encrypt new files before they are sent to the nodes"
    )
    room_per_person: int = Field(
        default=0, ge=0, description="How many bytes the files of one person may have. 0 for no limit"
    )
    node_timeout: float = 30.0
    tick_seconds: float = Field(default=15.0, gt=0, description="How often the monitor wakes")
    audit_every_seconds: float = Field(default=300.0, gt=0, description="Longest time between checks")
    relocate_after_seconds: float = Field(default=900.0, ge=0, description="How long a node may be gone")

    rebuilds: Literal["off", "docker"] = Field(
        default="off", description="Whether archived software may be run, in a container with no network"
    )
    trusted_rebuilds: frozenset[str] = Field(
        default=frozenset(),
        description="SHA-256 of archives the operator trusts to run as themselves, without a container",
    )
    rebuild_timeout: int = Field(default=300, gt=0)

    metrics_token: SecretStr | None = Field(
        default=None, description="Lets whoever sends it read /metrics. Without one there are no metrics"
    )

    groq_key: SecretStr | None = Field(
        default=None, description="Lets a model at Groq read questions. Without a key, fixed rules do"
    )
    ask_model: str = Field(
        default="openai/gpt-oss-120b", max_length=200, description="Which of Groq's models"
    )
    ask_seconds: float = Field(default=10.0, gt=0, description="How long to wait for it")
    ask_per_person: int = Field(
        default=20, ge=0, description="How many questions of one person go to Groq in a day. 0 for no limit"
    )

    session_hours: int = Field(default=12, gt=0)
    secure_cookies: bool = True
    allow_faults: bool = False
    account_requests: bool = Field(
        default=False, description="Whether visitors may ask for an account, which an admin then approves"
    )
    notice: str = Field(
        default="", max_length=600, description="What everyone should know before they keep anything here"
    )
    demo: bool = False
    demo_read_only: bool = Field(
        default=False, description="Whether visitors of a demo may only look, as they should on the internet"
    )
    web_root: Path | None = None
    measurements: Path | None = None
    samples: Path | None = None

    @field_validator("metrics_token")
    @classmethod
    def _hard_to_guess(cls, token: SecretStr | None) -> SecretStr | None:
        # Compose files pass a setting that nobody filled in as an empty one.
        if token is None or not token.get_secret_value():
            return None
        if len(token.get_secret_value()) < 24:
            raise ValueError("use at least 24 characters")
        return token

    @field_validator("groq_key")
    @classmethod
    def _filled_in(cls, key: SecretStr | None) -> SecretStr | None:
        # Copied by hand, so a space or a line end may have come along.
        given = key.get_secret_value().strip() if key else ""
        return SecretStr(given) if given else None

    @field_validator("nodes")
    @classmethod
    def _distinct(cls, nodes: list[NodeAddress]) -> list[NodeAddress]:
        if len({node.name for node in nodes}) != len(nodes):
            raise ValueError("node names must be unique")
        return nodes

    @model_validator(mode="after")
    def _policies_fit(self) -> Settings:
        fitting = [option for option in self.policies if option.n <= len(self.nodes)]
        if not fitting:
            raise ValueError("no storage policy fits the number of nodes")
        self.policies = fitting
        return self

    @model_validator(mode="after")
    def _can_be_shared(self) -> Settings:
        if self.shared and not self.database_url.startswith("postgresql"):
            raise ValueError("only vaults that use PostgreSQL can share their database")
        return self

    @property
    def key_path(self) -> Path:
        return self.key_file or self.data / "vault-key.pem"

    @cached_property
    def url(self) -> str:
        return self.database_url or f"sqlite:///{(self.data / 'catalogue.db').as_posix()}"

    @property
    def quorum(self) -> int:
        """How many witnesses must cosign a tree head before it counts as witnessed."""
        return len(self.nodes) // 2 + 1

    def option(self, policy_id: str | None) -> PolicyOption:
        if not policy_id:
            return self.policies[0]
        match = next((option for option in self.policies if option.id == policy_id), None)
        if match is None:
            raise ValueError("unknown storage policy")
        return match

    def describe(self, k: int, n: int) -> dict[str, Any]:
        known = next((option.label for option in self.policies if (option.k, option.n) == (k, n)), None)
        label = known or (f"{n} copies" if k == 1 else f"Coded, any {k} of {n}")
        return {"label": label, "k": k, "n": n, "tolerates": n - k}
