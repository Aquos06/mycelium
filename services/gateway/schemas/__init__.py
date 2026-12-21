"""Every shape the gateway speaks, in one place.

kinds.py        the provider kinds: protocol, default endpoint and key env var per vendor
config.py       providers.yaml: GatewayConfig -> SlotConfig -> ProviderConfig
embedding.py    rpc.llm.embed: EmbedRequest in, EmbedResult from a provider, EmbedReply out
decide.py       rpc.llm.decide: a question and candidates in, a score per candidate out
completion.py   rpc.llm.complete: CompletionRequest in, CompletionResult from a provider, CompletionReply out
usage.py        the monthly spend counter in KV and the rpc.llm.usage reply
describe.py     rpc.llm.config: the loaded slots and providers with key states, for the settings page
models.py       rpc.llm.models and rpc.llm.config.set: a vendor's model list, and the choices kept over the seed
trace.py        what goes on trace.llm and trace.llm.shadow
"""

from .completion import CompletionReply, CompletionRequest, CompletionResult, StreamDelta, ToolCall, Usage
from .config import GatewayConfig, KeyState, ProviderConfig, SlotConfig, SlotTask
from .decide import Candidate, DecideReply, DecideRequest, DecideResult, Score, ScoreSheet
from .describe import ConfigReply, KeySource, ProviderInfo, SlotInfo
from .embedding import EmbedReply, EmbedRequest, EmbedResult
from .kinds import KINDS, KindInfo, Protocol, ProviderKind
from .models import Choices, ConfigChange, ModelChoice, ModelInfo, ModelsReply, ModelsRequest, SlotChoice
from .trace import LlmTrace, ShadowResult, ShadowSide, ShadowTrace
from .usage import UsageRecord, UsageReply

__all__ = [
    "CompletionReply",
    "CompletionRequest",
    "CompletionResult",
    "ToolCall",
    "Usage",
    "StreamDelta",
    "GatewayConfig",
    "KeyState",
    "ProviderConfig",
    "SlotConfig",
    "SlotTask",
    "Candidate",
    "DecideReply",
    "DecideRequest",
    "DecideResult",
    "Score",
    "ScoreSheet",
    "EmbedReply",
    "EmbedRequest",
    "EmbedResult",
    "ConfigReply",
    "KeySource",
    "ProviderInfo",
    "SlotInfo",
    "Choices",
    "ConfigChange",
    "ModelChoice",
    "ModelInfo",
    "ModelsReply",
    "ModelsRequest",
    "SlotChoice",
    "KINDS",
    "KindInfo",
    "Protocol",
    "ProviderKind",
    "LlmTrace",
    "ShadowResult",
    "ShadowSide",
    "ShadowTrace",
    "UsageRecord",
    "UsageReply",
]
