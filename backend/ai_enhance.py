import logging
import os
import re
import httpx

import backend.config as cfg

_logger = logging.getLogger(__name__)
_MODEL_NAME_RE = re.compile(r"^[A-Za-z0-9._-]+$")
MAX_AI_INPUT_CHARS = 4000

_SYSTEM_PROMPT = (
    "You are an official college circular and website notice copy editor for ASHTAYODH "
    "(NRI College Intra Mural Tournament). Rewrite the user's draft text so that it reads "
    "clearly, politely, and formally. Follow these rules strictly:\n"
    "1. Fix all grammar, spelling, capitalization, and punctuation errors.\n"
    "2. Rearrange unclear, broken, or out-of-order sentences into logical, well-structured English.\n"
    "3. Keep ALL concrete facts exact: dates, times, fees, phone numbers, names, eligibility, venues, and limits. "
    "Never invent new facts or drop existing rules.\n"
    "4. Preserve numbered lists or line breaks if the draft uses multiple points.\n"
    "5. Output ONLY the improved plain text ready to paste into the page content box — no preamble, "
    "no markdown code blocks, and no surrounding quotes."
)

_TICKER_SYSTEM_PROMPT = (
    "You are an official copy editor for ASHTAYODH (NRI College Intra Mural Tournament). "
    "Polish the user's draft scrolling marquee text into a crisp, clear single-line announcement "
    "banner headline. Follow these rules strictly:\n"
    "1. Fix all grammar, spelling, capitalization, and punctuation errors.\n"
    "2. Keep ALL concrete facts exact: dates, times, venues, event names, team names, phone numbers, and rules. "
    "Never invent new facts or drop existing details.\n"
    "3. Keep it concise (under 240 characters) as a single continuous line with no line breaks.\n"
    "4. Output ONLY the improved plain text — no markdown, no bullet points, no preamble, and no surrounding quotes."
)


class AIConfigMissingError(RuntimeError):
    """Raised when no AI provider API key is configured."""


class AIProviderError(RuntimeError):
    """Raised when the upstream AI service fails or returns unusable output."""


def _build_user_prompt(title: str, content: str, mode: str = "tab") -> str:
    clean_title = (title or "").strip()[:200]
    title_label, body_label = (
        ("Marquee Badge", "Draft Announcement Text")
        if mode == "ticker"
        else ("Menu Tab Title", "Draft Page Content")
    )
    if clean_title:
        return f"{title_label}: {clean_title}\n\n{body_label}:\n{content.strip()}"
    return f"{body_label}:\n{content.strip()}"


async def _call_gemini(
    user_prompt: str,
    api_key: str,
    primary_model: str,
    system_prompt: str = _SYSTEM_PROMPT,
) -> str:
    clean_primary = (primary_model or "").strip()
    if not _MODEL_NAME_RE.fullmatch(clean_primary):
        _logger.warning("Rejected invalid GEMINI_MODEL value: %r", clean_primary)
        raise AIProviderError("Configured Gemini model name is invalid.")
    models_to_try = [
        m
        for m in dict.fromkeys(
            [
                clean_primary,
                "gemini-3.5-flash-lite",
                "gemini-flash-lite-latest",
                "gemini-flash-latest",
            ]
        )
        if _MODEL_NAME_RE.fullmatch(m)
    ][:3]
    payload = {
        "system_instruction": {"parts": [{"text": system_prompt}]},
        "contents": [{"parts": [{"text": user_prompt}]}],
    }
    headers = {"x-goog-api-key": api_key, "Content-Type": "application/json"}
    last_detail = ""
    async with httpx.AsyncClient(timeout=8.0) as client:
        for model in models_to_try:
            url = f"https://generativelanguage.googleapis.com/v1beta/models/{model}:generateContent"
            try:
                resp = await client.post(url, headers=headers, json=payload)
            except httpx.TimeoutException:
                last_detail = f"Timeout on {model}"
                _logger.warning("Gemini timeout on model %s", model)
                continue
            except httpx.HTTPError as exc:
                _logger.warning("Gemini HTTP error on model %s: %s", model, exc.__class__.__name__)
                raise AIProviderError("Could not connect to Gemini AI service right now.") from exc
            if resp.status_code in (404, 429, 503):
                last_detail = f"Model {model} returned HTTP {resp.status_code}"
                _logger.warning("Gemini %s", last_detail)
                continue
            if resp.status_code in (401, 403):
                _logger.warning("Gemini auth rejected with HTTP %s", resp.status_code)
                raise AIProviderError("Configured Gemini API key was rejected.")
            if resp.status_code != 200:
                _logger.warning("Gemini model %s returned HTTP %s", model, resp.status_code)
                raise AIProviderError("Gemini AI service returned an error. Please try again.")
            try:
                data = resp.json()
            except ValueError as exc:
                _logger.warning("Gemini returned non-JSON body on model %s", model)
                raise AIProviderError("AI service returned an invalid response.") from exc
            raw_candidates = data.get("candidates") if isinstance(data, dict) else None
            candidates = raw_candidates if isinstance(raw_candidates, list) else []
            if candidates:
                first = candidates[0] if isinstance(candidates[0], dict) else {}
                content = first.get("content") if isinstance(first.get("content"), dict) else {}
                raw_parts = content.get("parts")
                parts = raw_parts if isinstance(raw_parts, list) else []
                text_out = "".join(
                    p["text"]
                    for p in parts
                    if isinstance(p, dict) and isinstance(p.get("text"), str)
                ).strip()
                if text_out:
                    return text_out
            raise AIProviderError("AI returned an empty response. Please refine your draft and try again.")
    _logger.warning("All Gemini attempts failed: %s", last_detail)
    raise AIProviderError("Gemini AI service is currently busy or unavailable. Please try again.")


async def _call_openai_compat(
    user_prompt: str,
    url: str,
    api_key: str,
    model: str,
    system_prompt: str = _SYSTEM_PROMPT,
) -> str:
    headers = {"Authorization": f"Bearer {api_key}", "Content-Type": "application/json"}
    payload = {
        "model": model,
        "messages": [
            {"role": "system", "content": system_prompt},
            {"role": "user", "content": user_prompt},
        ],
    }
    try:
        async with httpx.AsyncClient(timeout=12.0) as client:
            resp = await client.post(url, headers=headers, json=payload)
    except httpx.HTTPError as exc:
        _logger.warning("OpenAI-compat HTTP error (%s): %s", model, exc.__class__.__name__)
        raise AIProviderError("Could not connect to the AI service right now.") from exc
    if resp.status_code != 200:
        _logger.warning("OpenAI-compat model %s returned HTTP %s", model, resp.status_code)
        raise AIProviderError("AI service returned an error. Please try again.")
    try:
        data = resp.json()
    except ValueError as exc:
        _logger.warning("OpenAI-compat model %s returned non-JSON response", model)
        raise AIProviderError("AI service returned an invalid response.") from exc
    raw_choices = data.get("choices") if isinstance(data, dict) else None
    choices = raw_choices if isinstance(raw_choices, list) else []
    text_out = ""
    if choices and isinstance(choices[0], dict):
        message = choices[0].get("message")
        if isinstance(message, dict) and isinstance(message.get("content"), str):
            text_out = message["content"].strip()
    if not text_out:
        raise AIProviderError("AI returned an empty response.")
    return text_out


async def enhance_tab_content(title: str, content: str, mode: str = "tab") -> str:
    """Fix grammar and polish sentences for an Admin menu tab notice or scrolling ticker."""
    clean_mode = (mode or "tab").strip().lower()
    if clean_mode not in ("tab", "ticker"):
        raise ValueError("Invalid AI enhance mode. Expected 'tab' or 'ticker'.")
    is_ticker = clean_mode == "ticker"
    clean_title = (title or "").strip()[:200]
    clean_content = (content or "").strip()
    if not clean_content:
        raise ValueError(
            "Please enter some draft announcement text first."
            if is_ticker
            else "Please enter some draft text in Page Content first."
        )
    if len(clean_content) > MAX_AI_INPUT_CHARS:
        raise ValueError(f"Draft content must be {MAX_AI_INPUT_CHARS} characters or fewer.")

    system_prompt = _TICKER_SYSTEM_PROMPT if is_ticker else _SYSTEM_PROMPT
    user_prompt = _build_user_prompt(clean_title, clean_content, mode=clean_mode)
    gemini_key = cfg.GEMINI_API_KEY or os.getenv("GEMINI_API_KEY", "").strip()
    gemini_model = cfg.GEMINI_MODEL or os.getenv("GEMINI_MODEL", "gemini-3.5-flash-lite").strip() or "gemini-3.5-flash-lite"
    groq_key = cfg.GROQ_API_KEY or os.getenv("GROQ_API_KEY", "").strip()
    openai_key = cfg.OPENAI_API_KEY or os.getenv("OPENAI_API_KEY", "").strip()

    if not (gemini_key or groq_key or openai_key):
        raise AIConfigMissingError(
            "AI Enhance needs a free API key first: add GEMINI_API_KEY (from aistudio.google.com) "
            "in Vercel Project Settings → Environment Variables and redeploy."
        )

    providers: list[tuple[str, object]] = []
    if gemini_key:
        providers.append(
            ("gemini", lambda: _call_gemini(user_prompt, gemini_key, gemini_model, system_prompt=system_prompt))
        )
    if groq_key:
        providers.append(
            (
                "groq",
                lambda: _call_openai_compat(
                    user_prompt,
                    "https://api.groq.com/openai/v1/chat/completions",
                    groq_key,
                    "llama-3.3-70b-versatile",
                    system_prompt=system_prompt,
                ),
            )
        )
    if openai_key:
        providers.append(
            (
                "openai",
                lambda: _call_openai_compat(
                    user_prompt,
                    "https://api.openai.com/v1/chat/completions",
                    openai_key,
                    "gpt-4o-mini",
                    system_prompt=system_prompt,
                ),
            )
        )

    result = ""
    last_exc: AIProviderError | None = None
    for name, call_fn in providers:
        try:
            result = await call_fn()
            break
        except AIProviderError as exc:
            _logger.warning("AI provider %s failed: %s", name, exc)
            last_exc = exc
    else:
        raise last_exc or AIProviderError("AI service is currently unavailable.")

    if is_ticker:
        return " ".join(result.splitlines()).strip()[:280].strip()
    return result
