import os
import ssl
import time
from datetime import timezone
from email.utils import parsedate_to_datetime
from urllib.error import HTTPError, URLError
from urllib.parse import quote
from urllib.request import HTTPRedirectHandler, Request, build_opener

from .core import append, canonical, now, read, require, rows, strict_json


GROQ_IDS = {"qwen": "qwen/qwen3.8-27b", "judge": "openai/gpt-oss-120b"}
CAPS = {
    "gemini": {"rpm": 15, "rpd": 500},
    "qwen": {"rpm": 30, "rpd": 1000, "tpm": 8000, "tpd": 200000},
    "judge": {"rpm": 30, "rpd": 1000, "tpm": 8000, "tpd": 200000},
}


def configuration(path):
    obj = read(path)
    require(isinstance(obj, dict) and set(obj) ==
            {"free_only_confirmed", "quota_confirmation", "max_attempts", "models"},
            "Campos inválidos na configuração")
    require(obj["free_only_confirmed"] is True, "Confirme que as contas são gratuitas e sem faturamento")
    require(isinstance(obj["quota_confirmation"], str) and obj["quota_confirmation"].strip(),
            "Registre a confirmação das cotas no painel")
    require(type(obj["max_attempts"]) is int and 1 <= obj["max_attempts"] <= 5, "Use 1–5 tentativas")
    models = obj["models"]
    require(isinstance(models, dict) and set(models) == set(CAPS), "Use somente os três modelos do protocolo")
    for role, model in models.items():
        require(isinstance(model, dict) and set(model) == {"id", "limits", "reasoning", "temperature_unavailable"},
                f"Configuração inválida para {role}")
        unavailable = model["temperature_unavailable"]
        require(unavailable is None or (isinstance(unavailable, str) and unavailable.strip()),
                f"Registre a evidência de que temperatura 0 está indisponível para {role}, ou use null")
        model_id = model["id"]
        require(isinstance(model_id, str) and model_id.isascii() and
                all(character.isalnum() or character in "-._/" for character in model_id),
                f"ID inválido para {role}")
        if role == "gemini":
            require(model_id.startswith("gemini-") and "/" not in model_id, "Informe o ID exato do Gemini")
        else:
            require(model_id == GROQ_IDS[role], f"ID fora do protocolo para {role}")
        limits = model["limits"]
        require(isinstance(limits, dict) and set(limits) == {"rpm", "tpm", "rpd", "tpd"},
                f"Informe RPM, TPM, RPD e TPD para {role}")
        for key, limit in limits.items():
            require(type(limit) is int and 0 < limit <= CAPS[role].get(key, limit),
                    f"Cota inválida para {role}/{key}")
        reasoning = model["reasoning"]
        require(isinstance(reasoning, dict), f"Configuração de raciocínio inválida para {role}")
        if role == "gemini":
            require(set(reasoning) in (set(), {"thinkingBudget"}, {"thinkingLevel"}),
                    "Use thinkingBudget, thinkingLevel ou {} conforme a configuração Gemini")
            if "thinkingBudget" in reasoning:
                require(type(reasoning["thinkingBudget"]) is int and reasoning["thinkingBudget"] >= -1,
                        "thinkingBudget inválido")
            if "thinkingLevel" in reasoning:
                require(reasoning["thinkingLevel"] in ("MINIMAL", "LOW", "MEDIUM", "HIGH"),
                        "thinkingLevel inválido")
        else:
            require(set(reasoning) <= {"reasoning_effort"} and
                    reasoning.get("reasoning_effort", "default") in ("default", "none", "low", "medium", "high"),
                    f"reasoning_effort inválido para {role}")
            require(reasoning.get("reasoning_effort") != "default", "Use {} para o padrão do fornecedor")
    return obj


class ProviderError(Exception):
    def __init__(self, kind, status=None, retry_after=None, retryable=False):
        self.kind = kind
        self.status = status
        self.retry_after = retry_after
        self.retryable = retryable
        super().__init__(kind)


def retry_delay(headers):
    value = headers.get("Retry-After")
    if value:
        try:
            return max(0, int(value))
        except ValueError:
            try:
                date = parsedate_to_datetime(value)
                return max(0, date.replace(tzinfo=date.tzinfo or timezone.utc).timestamp() - time.time())
            except (ValueError, TypeError, OverflowError):
                pass
    milliseconds = headers.get("retry-after-ms", "")
    return int(milliseconds) / 1000 if milliseconds.isdecimal() else None


class NoRedirect(HTTPRedirectHandler):
    def redirect_request(self, *args, **kwargs):
        return None


def http_error(status, headers):
    return ProviderError("http", status, retry_delay(headers), status in (408, 429, 500, 502, 503, 504))


def request_parameters(role, model):
    temperature = {"temperature": 0} if model["temperature_unavailable"] is None else {}
    if role == "gemini":
        options = {"maxOutputTokens": 2048, "candidateCount": 1, **temperature}
        if model["reasoning"]:
            options["thinkingConfig"] = model["reasoning"]
        return options
    return {"max_completion_tokens": 2048, "n": 1, **temperature, **model["reasoning"]}


class Providers:
    def __init__(self, config):
        self.models = config["models"]
        self.keys = {name: os.environ.get(variable) for name, variable in
                     (("gemini", "GEMINI_API_KEY"), ("groq", "GROQ_API_KEY"))}
        require(all(self.keys.values()), "Defina GEMINI_API_KEY e GROQ_API_KEY no ambiente")
        self.opener = build_opener(NoRedirect)

    def request(self, role, endpoint, payload=None):
        raw = self._google_request(endpoint, payload) if role == "gemini" else self._groq_request(endpoint, payload)
        try:
            obj = strict_json(raw)
        except ValueError:
            raise ProviderError("envelope JSON inválido") from None
        if not isinstance(obj, dict):
            raise ProviderError("envelope de API inválido")
        return obj

    def _google_request(self, endpoint, payload):
        base = "https://generativelanguage.googleapis.com/v1beta/"
        headers = {"x-goog-api-key": self.keys["gemini"], "Content-Type": "application/json"}
        data = canonical(payload) if payload is not None else None
        request = Request(base + endpoint, data=data, headers=headers)
        try:
            with self.opener.open(request, timeout=90) as response:
                return response.read()
        except HTTPError as exc:
            with exc:
                raise http_error(exc.code, exc.headers) from None
        except (URLError, TimeoutError, OSError):
            raise ProviderError("transporte", retryable=True) from None

    def _groq_request(self, endpoint, payload):
        try:
            import groq
            import httpx
        except ImportError:
            raise ProviderError("instale o SDK Groq conforme requirements.txt") from None
        # Use the system's trusted CAs, as for Gemini, and let the experiment manage retries.
        transport = httpx.Client(verify=ssl.create_default_context(), trust_env=False, follow_redirects=False)
        try:
            with groq.Groq(api_key=self.keys["groq"], base_url="https://api.groq.com", timeout=90,
                           max_retries=0, http_client=transport) as client:
                if endpoint == "models":
                    response = client.models.with_raw_response.list()
                else:
                    require(endpoint == "chat/completions", "Rota Groq fora do protocolo")
                    response = client.chat.completions.with_raw_response.create(**payload)
                return response.read()
        except groq.APIStatusError as exc:
            raise http_error(exc.status_code, exc.response.headers) from None
        except groq.APIConnectionError:
            raise ProviderError("transporte Groq", retryable=True) from None

    def catalogue(self):
        gemini = self.models["gemini"]["id"]
        entry = self.request("gemini", f"models/{quote(gemini, safe='')}")
        name = str(entry.get("displayName", "")).casefold().replace("-", " ")
        require(entry.get("name") == f"models/{gemini}" and "gemini 3.5 flash lite" in name and
                "generateContent" in entry.get("supportedGenerationMethods", []) and
                entry.get("outputTokenLimit", 0) >= 2048,
                "Catálogo Gemini não confirma Gemini 3.5 Flash-Lite com saída de 2048 tokens")
        groq = self.request("qwen", "models")
        entries = {model.get("id"): model for model in groq.get("data", [])}
        result = {"gemini": entry}
        for role, model_id in GROQ_IDS.items():
            model = entries.get(model_id)
            require(model and model.get("active") is not False and
                    (model.get("max_completion_tokens") or 2048) >= 2048,
                    f"Catálogo Groq não confirma disponibilidade de {model_id}")
            result[role] = model
        return result

    def payload(self, role, prompt):
        model = self.models[role]
        options = request_parameters(role, model)
        if role == "gemini":
            return {"contents": [{"role": "user", "parts": [{"text": prompt}]}], "generationConfig": options}
        return {"model": model["id"], "messages": [{"role": "user", "content": prompt}],
                **options}

    def generate(self, role, payload):
        if role == "gemini":
            model = self.models[role]["id"]
            obj = self.request(role, f"models/{quote(model, safe='')}:generateContent", payload)
            candidates = obj.get("candidates") or []
            if not isinstance(candidates, list) or any(not isinstance(candidate, dict) for candidate in candidates):
                raise ProviderError("lista de candidatos inválida")
            candidate = candidates[0] if candidates else {}
            content = candidate.get("content") or {}
            parts = content.get("parts", []) if isinstance(content, dict) else None
            if not isinstance(parts, list) or any(not isinstance(part, dict) or
                                                  not isinstance(part.get("text", ""), str) for part in parts):
                raise ProviderError("texto Gemini com estrutura inválida")
            usage = obj.get("usageMetadata") or {}
            if not isinstance(usage, dict):
                usage = {}
            raw = "".join(part.get("text", "") for part in parts if not part.get("thought"))
            return {"raw": raw, "finish": candidate.get("finishReason"), "usage": usage,
                    "total_tokens": usage.get("totalTokenCount"), "version": obj.get("modelVersion"),
                    "response_id": obj.get("responseId"), "candidate_count": len(candidates)}
        obj = self.request(role, "chat/completions", payload)
        choices = obj.get("choices") or []
        if not isinstance(choices, list) or any(not isinstance(choice, dict) for choice in choices):
            raise ProviderError("lista de escolhas inválida")
        choice = choices[0] if choices else {}
        usage = obj.get("usage") or {}
        if not isinstance(usage, dict):
            usage = {}
        message = choice.get("message") or {}
        return {"raw": message.get("content") if isinstance(message, dict) else None, "finish": choice.get("finish_reason"),
                "usage": usage, "total_tokens": usage.get("total_tokens"), "version": obj.get("model"),
                "response_id": obj.get("id"), "system_fingerprint": obj.get("system_fingerprint"),
                "candidate_count": len(choices)}


class QuotaPause(Exception):
    pass


class Quotas:
    """Reserve before sending. Outstanding requests retain their reservation."""

    def __init__(self, path, clock=time.time, sleep=time.sleep):
        self.path = path
        self.clock = clock
        self.sleep = sleep

    def reserve(self, role, limits, estimate, token):
        require(estimate <= min(limits["tpm"], limits["tpd"]),
                f"Reserva de tokens excede a cota de {role}; nenhuma chamada foi enviada")
        while True:
            current = self.clock()
            history = [row for row in rows(self.path) if row["role"] == role]
            actual = {row["id"]: row["tokens"] for row in history if row["kind"] == "usage"}
            blocks = [row["until"] for row in history if row["kind"] == "cooldown"]
            reservations = [row for row in history if row["kind"] == "reservation"]
            ready = max([current, *blocks])
            windows = [(60, "rpm", "tpm"), (86400, "rpd", "tpd")]
            if "rph" in limits and "tph" in limits:
                windows.append((3600, "rph", "tph"))
            for seconds, request_cap, token_cap in windows:
                active = sorted((row for row in reservations if row["time"] + seconds > current),
                                key=lambda row: row["time"])
                count = len(active)
                tokens = sum(actual.get(row["id"], row["tokens"]) for row in active)
                for row in active:
                    if count + 1 <= limits[request_cap] and tokens + estimate <= limits[token_cap]:
                        break
                    ready = max(ready, row["time"] + seconds)
                    count -= 1
                    tokens -= actual.get(row["id"], row["tokens"])
            wait = ready - current
            if wait <= 0:
                append(self.path, {"kind": "reservation", "role": role, "id": token, "time": current,
                                   "at": now(), "tokens": estimate})
                return
            if wait > 60:
                raise QuotaPause(f"Cota de {role}: retome em pelo menos {int(wait) + 1} s")
            self.sleep(wait + 0.01)

    def settle(self, role, token, actual, source="provider"):
        if type(actual) is int and actual > 0:
            append(self.path, {"kind": "usage", "role": role, "id": token, "at": now(), "tokens": actual,
                               "source": source})

    def cooldown(self, role, seconds):
        append(self.path, {"kind": "cooldown", "role": role, "at": now(), "until": self.clock() + seconds})
