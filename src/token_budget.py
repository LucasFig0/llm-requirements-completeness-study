import hashlib
import os
from functools import lru_cache
from urllib.request import urlopen

from .core import ROOT, ProtocolError, canonical, digest, require


VOCABULARY = "https://openaipublic.blob.core.windows.net/encodings/o200k_base.tiktoken"
VOCABULARY_SHA256 = "446a9538cb6c348e3516120d7c08b09f57c36495e2acfffe59a5bf8b0cfb1a2d"
OUTPUT_LIMIT = 2048
GROQ_ENVELOPE_MARGIN = 1024


@lru_cache(maxsize=1)
def harmony_encoding():
    try:
        from openai_harmony import HarmonyEncodingName, HarmonyError, load_harmony_encoding
    except ImportError:
        raise ProtocolError("Instale o tokenizador do juiz conforme requirements.txt") from None
    directory = ROOT / "results" / "token_cache"
    directory.mkdir(parents=True, exist_ok=True)
    cache = directory / hashlib.sha1(VOCABULARY.encode("utf-8")).hexdigest()
    if not cache.exists() or digest(cache.read_bytes()) != VOCABULARY_SHA256:
        try:
            with urlopen(VOCABULARY, timeout=30) as response:
                vocabulary = response.read()
        except OSError:
            raise ProtocolError("Falha ao obter o vocabulário público do juiz") from None
        require(digest(vocabulary) == VOCABULARY_SHA256, "SHA-256 do vocabulário do juiz divergente")
        temporary = cache.with_suffix(".tmp")
        temporary.write_bytes(vocabulary)
        temporary.replace(cache)
    previous = os.environ.get("TIKTOKEN_RS_CACHE_DIR")
    os.environ["TIKTOKEN_RS_CACHE_DIR"] = str(directory)
    try:
        return load_harmony_encoding(HarmonyEncodingName.HARMONY_GPT_OSS)
    except HarmonyError:
        raise ProtocolError("Falha ao carregar o vocabulário verificado do juiz") from None
    finally:
        if previous is None:
            del os.environ["TIKTOKEN_RS_CACHE_DIR"]
        else:
            os.environ["TIKTOKEN_RS_CACHE_DIR"] = previous


def reservation(role, payload, prompt):
    by_bytes = len(canonical(payload)) + 128 + OUTPUT_LIMIT
    if role != "judge" or by_bytes <= GROQ_ENVELOPE_MARGIN + OUTPUT_LIMIT:
        return by_bytes, "utf8_upper_bound"
    encoding = harmony_encoding()
    from openai_harmony import Conversation, Message, Role
    conversation = Conversation.from_messages([Message.from_role_and_content(Role.USER, prompt)])
    rendered = encoding.render_conversation_for_completion(conversation, Role.ASSISTANT)
    by_tokens = len(rendered) + GROQ_ENVELOPE_MARGIN + OUTPUT_LIMIT
    if by_tokens < by_bytes:
        return by_tokens, "gpt_oss_harmony_with_margin"
    return by_bytes, "utf8_upper_bound"
