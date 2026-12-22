"""PrivateGate - maskeli metinler için LLM istemci katmanı.

Güvenlik ilkesi: Bu modül yalnızca maskelenmiş metni alır; orijinal metni
veya eşleşme sözlüğünü (mapping) bilmez.
"""

from __future__ import annotations

import os
import re
from dataclasses import dataclass
from typing import List

try:
    from dotenv import load_dotenv
    load_dotenv()
except ImportError:
    pass

_TOKEN_RE = re.compile(r"\[[A-ZÇĞİÖŞÜ_]+_\d+\]")

_SYSTEM_PROMPT = (
    "Sen kurumsal bir yardımcı asistansın. Sana verilen metin KVKK/veri gizliliği "
    "kapsamında takma adlandırılmıştır. Metinde geçen [KİŞİ_1], [TCKN_1], [IBAN_1], "
    "[TELEFON_1], [EPOSTA_1], [KART_1], [DOGUM_TARIHI_1], [PLAKA_1], [PASAPORT_1] "
    "gibi köşeli parantezli etiketleri ASLA değiştirme, çevirme, silme, büyük/küçük "
    "harfini bozma ve boşluk ekleme. Yanıtında ilgili etiketleri aynen koru. "
    "Türkçe, net ve profesyonel yanıt ver."
)

_TASK_PROMPTS = {
    "summarize": "Aşağıdaki maskelenmiş metni 3-4 madde halinde net biçimde özetle:\n\n",
    "reply": (
        "Aşağıdaki maskelenmiş metne profesyonel, kibar ve çözüm odaklı bir yanıt "
        "taslağı yaz:\n\n"
    ),
}


@dataclass(frozen=True)
class LLMResponse:
    text: str
    provider: str
    preserved_tokens: List[str]
    missing_tokens: List[str]


def _check_tokens(masked_text: str, reply_text: str) -> tuple[List[str], List[str]]:
    expected = sorted(set(_TOKEN_RE.findall(masked_text)))
    preserved = [tok for tok in expected if tok in reply_text]
    missing = [tok for tok in expected if tok not in reply_text]
    return preserved, missing


def _mock_response(masked_text: str, task: str) -> str:
    tokens = sorted(set(_TOKEN_RE.findall(masked_text)))
    token_line = ", ".join(tokens) if tokens else "hassas veri etiketi bulunamadı"
    lines = [line.strip() for line in masked_text.splitlines() if line.strip()]
    preview = " ".join(lines)[:220] + ("..." if len(" ".join(lines)) > 220 else "")

    if task == "reply":
        salutation = "Sayın [KİŞİ_1]," if "[KİŞİ_1]" in tokens else "Merhaba,"
        return (
            f"{salutation}\n\n"
            "İlettiğiniz talep kayda alınmıştır. Başvurunuzda yer alan "
            f"referans bilgileri ({token_line}) güvenlik politikalarımız gereği "
            "kontrollü biçimde işlenecek ve en kısa sürede dönüş sağlanacaktır.\n\n"
            "İyi çalışmalar dileriz."
        )

    return (
        "Özet (Demo / Mock Modu):\n"
        f"- Korunan etiketler: {token_line}\n"
        f"- İçerik özeti: {preview}\n"
        "- Aksiyon: Kayıt ilgili ekip tarafından incelenerek sonuçlandırılmalıdır."
    )


def send_to_llm(
    masked_text: str,
    task: str = "summarize",
    mode: str = "mock",
) -> LLMResponse:
    """Yalnızca maskelenmiş metni seçilen sağlayıcıya gönderir."""
    if task not in _TASK_PROMPTS:
        raise ValueError("Geçersiz görev. 'summarize' veya 'reply' olmalı.")
    if mode not in ("mock", "openai", "gemini"):
        raise ValueError("Geçersiz mod. 'mock', 'openai' veya 'gemini' olmalı.")

    user_prompt = _TASK_PROMPTS[task] + masked_text

    if mode == "mock":
        reply_text = _mock_response(masked_text, task)
        provider = "Demo (Mock)"

    elif mode == "openai":
        api_key = os.getenv("OPENAI_API_KEY")
        if not api_key:
            raise RuntimeError("OPENAI_API_KEY bulunamadı. .env dosyasını kontrol edin.")
        from openai import OpenAI

        model = os.getenv("OPENAI_MODEL", "gpt-4o-mini")
        client = OpenAI(api_key=api_key)
        completion = client.chat.completions.create(
            model=model,
            messages=[
                {"role": "system", "content": _SYSTEM_PROMPT},
                {"role": "user", "content": user_prompt},
            ],
            temperature=0.2,
        )
        reply_text = completion.choices[0].message.content or ""
        provider = f"OpenAI ({model})"

    else:  # gemini
        api_key = os.getenv("GEMINI_API_KEY")
        if not api_key:
            raise RuntimeError("GEMINI_API_KEY bulunamadı. .env dosyasını kontrol edin.")
        from google import genai
        from google.genai import types

        model = os.getenv("GEMINI_MODEL", "gemini-2.5-flash")
        client = genai.Client(api_key=api_key)
        response = client.models.generate_content(
            model=model,
            contents=user_prompt,
            config=types.GenerateContentConfig(
                system_instruction=_SYSTEM_PROMPT,
                temperature=0.2,
            ),
        )
        reply_text = response.text or ""
        provider = f"Gemini ({model})"

    preserved, missing = _check_tokens(masked_text, reply_text)
    return LLMResponse(
        text=reply_text,
        provider=provider,
        preserved_tokens=preserved,
        missing_tokens=missing,
    )