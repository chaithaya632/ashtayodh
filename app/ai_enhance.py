import os
import httpx

import app.config as cfg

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


class AIConfigMissingError(RuntimeError):
    """Raised when no AI provider API key is configured."""


class AIProviderError(RuntimeError):
    """Raised when the upstream AI service fails or returns unusable output."""


def _build_user_prompt(title: str, content: str) -> str:
    clean_title = title.strip()
    if clean_title:
        return f"Menu Tab Title: {clean_title}\n\nDraft Page Content:\n{content.strip()}"
    return f"Draft Page Content:\n{content.strip()}"


async def _call_gemini(user_prompt: str, api_key: str, primary_model: str) -> str:
    models_to_try = list(
        dict.fromkeys(
            [
                primary_model,
                "gemini-3.5-flash-lite",
                "gemini-flash-lite-latest",
                "gemini-flash-latest",
                "gemini-3.1-flash-lite",
            ]
        )
    )
    payload = {
        "system_instruction": {"parts": [{"text": _SYSTEM_PROMPT}]},
        "contents": [{"parts": [{"text": user_prompt}]}],
    }
    headers = {"x-goog-api-key": api_key, "Content-Type": "application/json"}
    last_detail = ""
    async with httpx.AsyncClient(timeout=12) as client:
        for model in models_to_try:
            url = f"https://generativelanguage.googleapis.com/v1beta/models/{model}:generateContent"
            try:
                resp = await client.post(url, headers=headers, json=payload)
            except httpx.TimeoutException:
                last_detail = f"Timeout on {model}"
                continue
            except httpx.HTTPError as exc:
                raise AIProviderError("Could not connect to Gemini AI service right now.") from exc
            if resp.status_code in (404, 429, 503):
                last_detail = f"Model {model} returned HTTP {resp.status_code}"
                continue
            if resp.status_code in (401, 403):
                raise AIProviderError("Configured Gemini API key was rejected.")
            if resp.status_code != 200:
                last_detail = f"HTTP {resp.status_code}"
                raise AIProviderError(f"Gemini returned an error ({last_detail}).")
            data = resp.json()
            candidates = data.get("candidates") or []
            if candidates:
                parts = (candidates[0].get("content") or {}).get("parts") or []
                text_out = "".join(p.get("text", "") for p in parts if isinstance(p, dict)).strip()
                if text_out:
                    return text_out
            raise AIProviderError("AI returned an empty response. Please refine your draft and try again.")
    raise AIProviderError(f"Gemini AI service is currently busy or unavailable ({last_detail}).")


async def _call_openai_compat(user_prompt: str, url: str, api_key: str, model: str) -> str:
    headers = {"Authorization": f"Bearer {api_key}", "Content-Type": "application/json"}
    payload = {
        "model": model,
        "messages": [
            {"role": "system", "content": _SYSTEM_PROMPT},
            {"role": "user", "content": user_prompt},
        ],
    }
    try:
        async with httpx.AsyncClient(timeout=25) as client:
            resp = await client.post(url, headers=headers, json=payload)
    except httpx.HTTPError as exc:
        raise AIProviderError("Could not connect to the AI service right now.") from exc
    if resp.status_code != 200:
        raise AIProviderError(f"AI service returned HTTP {resp.status_code}.")
    data = resp.json()
    choices = data.get("choices") or []
    text_out = ((choices[0].get("message") or {}).get("content") or "").strip() if choices else ""
    if not text_out:
        raise AIProviderError("AI returned an empty response.")
    return text_out


async def enhance_tab_content(title: str, content: str) -> str:
    """Fix grammar and polish sentences for an Admin menu tab page notice."""
    clean_content = content.strip()
    if not clean_content:
        raise ValueError("Please enter some draft text in Page Content first.")
    if len(clean_content) > MAX_AI_INPUT_CHARS:
        raise ValueError(f"Draft content must be {MAX_AI_INPUT_CHARS} characters or fewer.")

    user_prompt = _build_user_prompt(title, clean_content)
    gemini_key = cfg.GEMINI_API_KEY or os.getenv("GEMINI_API_KEY", "").strip()
    gemini_model = cfg.GEMINI_MODEL or os.getenv("GEMINI_MODEL", "gemini-3.5-flash-lite").strip() or "gemini-3.5-flash-lite"
    groq_key = cfg.GROQ_API_KEY or os.getenv("GROQ_API_KEY", "").strip()
    openai_key = cfg.OPENAI_API_KEY or os.getenv("OPENAI_API_KEY", "").strip()
    if gemini_key:
        return await _call_gemini(user_prompt, gemini_key, gemini_model)
    if groq_key:
        return await _call_openai_compat(
            user_prompt,
            "https://api.groq.com/openai/v1/chat/completions",
            groq_key,
            "llama-3.3-70b-versatile",
        )
    if openai_key:
        return await _call_openai_compat(
            user_prompt,
            "https://api.openai.com/v1/chat/completions",
            openai_key,
            "gpt-4o-mini",
        )
    raise AIConfigMissingError(
        "AI Enhance needs a free API key first: add GEMINI_API_KEY (from aistudio.google.com) "
        "in Vercel Project Settings → Environment Variables and redeploy."
    )
